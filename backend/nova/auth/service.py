import uuid
from functools import lru_cache
import asyncio
import hashlib
import secrets
from nova.auth.emails import send_password_reset_email
import jwt
from datetime import datetime, timedelta, timezone
from passlib.context import CryptContext
from nova.settings import settings
from nova.storage.mongo import get_users_collection
from nova.observability.logger import get_logger
from bson import ObjectId
from bson.errors import InvalidId
from nova.auth.token_revocation import is_refresh_token_usable, retire_refresh_token

logger = get_logger(__name__)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

EMAIL_VERIFICATION_HOURS = 24
_BAD_CREDENTIALS = "Invalid email or password"


@lru_cache(maxsize=1)
def _unknown_user_hash() -> str:
    """Checked when an email is unknown, so the reply takes as long as for a real account."""
    return pwd_context.hash(secrets.token_urlsafe(32))


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def signup_block_reason(email: str) -> str | None:
    """Why this address may not register, or None when it may."""
    if settings.SIGNUP_EMAIL_DOMAINS:
        domain = email.strip().lower().rpartition("@")[2]
        if domain not in settings.SIGNUP_EMAIL_DOMAINS:
            return "Use your company email address to sign up."
    elif settings.APP_ENV == "production":
        return "Sign-up is closed. Ask your administrator for access."
    return None


def hash_password(password: str) -> str:
    """Hash a password using bcrypt, truncating to 72 bytes to avoid algorithm limits."""
    # Bcrypt has a 72-byte limit for the input password.
    truncated_password = password[:72]
    return pwd_context.hash(truncated_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain password against a hashed one, truncating to 72 bytes."""
    try:
        truncated_password = plain_password[:72]
        return pwd_context.verify(truncated_password, hashed_password)
    except Exception as e:
        logger.error(f"Password verification failed: {e}")
        return False


def create_access_token(data: dict) -> str:
    """Create a short-lived JWT access token."""
    to_encode = data.copy()

    now = datetime.now(timezone.utc)
    expire = now + timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )

    to_encode.update({
        "exp": expire,
        "iat": now,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "token_version": data.get("token_version", 1),
    })

    return jwt.encode(
        to_encode,
        settings.JWT_SECRET,
        algorithm=settings.JWT_ALGORITHM
    )


def create_refresh_token(data: dict, *, expires_at: int | None = None) -> str:
    """Create a long-lived JWT refresh token. A replacement keeps the first one's expiry."""
    to_encode = data.copy()

    now = datetime.now(timezone.utc)
    expire = now + timedelta(
        days=settings.REFRESH_TOKEN_EXPIRE_DAYS
    )

    to_encode.update({
        "exp": expires_at or expire,
        "iat": now,
        "type": "refresh",
        "jti": str(uuid.uuid4()),
        "token_version": data.get("token_version", 1),
    })

    return jwt.encode(
        to_encode,
        settings.JWT_REFRESH_SECRET,
        algorithm=settings.JWT_ALGORITHM
    )

async def register_user(name: str, email: str, password: str) -> str | None:
    """Register a new user in MongoDB.

    Returns the token to email when the address must be confirmed first. Then a taken
    address returns None instead of an error, so sign-up does not reveal who has an account.
    """
    users = get_users_collection()
    verify = settings.REQUIRE_EMAIL_VERIFICATION
    verification: dict = {}
    raw_token = None
    if verify:
        raw_token = secrets.token_urlsafe(32)
        verification = {
            "email_verified": False,
            "email_verification_token_hash": _hash_token(raw_token),
            "email_verification_expires_at": datetime.now(timezone.utc)
            + timedelta(hours=EMAIL_VERIFICATION_HOURS),
        }
    password_hash = hash_password(password)

    # Check if user already exists
    existing = await users.find_one({"email": email.lower()})
    if existing:
        if not verify:
            raise ValueError("A user with this email already exists")
        if existing.get("email_verified") is not False:
            return None
        # Nobody has confirmed this address yet, so the latest sign-up replaces it. This
        # also re-sends a lost email, and stops someone from reserving another's address.
        replaced = await users.update_one(
            {"_id": existing["_id"], "email_verified": False},
            {"$set": {"name": name, "password": password_hash, **verification}},
        )
        return raw_token if replaced.modified_count else None

    user_doc = {
        "name": name,
        "email": email.lower(),
        "password": password_hash,
        **verification,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "hit_counts": {
            "openai": 0,
            "vision": 0,
            "document": 0,
            "search": 0,
            "language": 0,
            "speech": 0,
            "translator": 0,
            "content_safety": 0,
            "video_analysis": 0,
        },
        "agent_hits": {
            "call_audit": 0,
            "recruitment": 0,
            "group_discussion": 0,
            "compliance_policy": 0,
            "data_insights": 0,
            "invoice_finance": 0,
            "legal_agent": 0,
        },
        "storage_used_bytes": 0,
        "storage_limit_bytes": 500 * 1024 * 1024,
    }

    await users.insert_one(user_doc)
    return raw_token


async def verify_email(token: str, password: str) -> None:
    """Confirm a new account's address.

    The password is needed too: whoever registered someone else's address does not have
    the token, and the real owner of the address does not have that password.
    """
    users = get_users_collection()
    query = {
        "email_verified": False,
        "email_verification_token_hash": _hash_token(token),
        "email_verification_expires_at": {"$gt": datetime.now(timezone.utc)},
    }
    user = await users.find_one(query)
    if not user:
        raise ValueError("The confirmation link is invalid or has expired.")
    if not verify_password(password, user["password"]):
        raise PermissionError("That password does not match the one chosen at sign-up.")
    result = await users.update_one(
        {"_id": user["_id"], **query},
        {
            "$set": {"email_verified": True},
            "$unset": {"email_verification_token_hash": "", "email_verification_expires_at": ""},
        },
    )
    if result.modified_count != 1:
        raise ValueError("The confirmation link is invalid or has expired.")


def issue_tokens(user: dict) -> dict:
    """The access and refresh tokens a signed-in user gets, however they signed in."""
    token_data = {
        "sub": str(user["_id"]),
        "email": user["email"],
        "name": user["name"],
        "token_version": user.get("token_version", 1),
    }
    return {"access_token": create_access_token(token_data), "refresh_token": create_refresh_token(token_data)}


class BadCredentials(ValueError):
    """The email and password do not match an account."""


async def authenticate_user(email: str, password: str) -> dict:
    """Authenticate user and return tokens."""
    users = get_users_collection()
    user = await users.find_one({"email": email.lower()})

    if not user:
        verify_password(password, _unknown_user_hash())
        raise BadCredentials(_BAD_CREDENTIALS)

    if not verify_password(password, user["password"]):
        raise BadCredentials(_BAD_CREDENTIALS)

    if user.get("email_verified") is False:
        raise ValueError("Confirm your email address first, using the link we sent you.")

    return {
        **issue_tokens(user),
        "token_type": "bearer",
        "user": {
            "id": str(user["_id"]),
            "name": user["name"],
            "email": user["email"],
            "created_at": user.get("created_at", ""),
            "hit_counts": user.get("hit_counts", {}),
            "agent_hits": user.get("agent_hits", {}),
            "storage_used_bytes": user.get("storage_used_bytes", 0),
            "storage_limit_bytes": user.get("storage_limit_bytes", 500 * 1024 * 1024),
        },
    }

async def refresh_access_token(refresh_token: str) -> dict:
    """Validate refresh token and issue a new access token."""

    try:
        payload = jwt.decode(
            refresh_token,
            settings.JWT_REFRESH_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
            options={
                "require": ["exp", "sub", "jti", "token_version"]
            },
        )

        # 1. Validate token type
        if payload.get("type") != "refresh":
            raise ValueError("Invalid token type")

        user_id = payload.get("sub")
        jti = payload.get("jti")
        token_version = payload.get("token_version")

        # 2. Validate required claims
        if (
            not isinstance(user_id, str)
            or not user_id
            or not isinstance(jti, str)
            or not jti
            or type(token_version) is not int
        ):
            raise ValueError("Invalid refresh token payload")

        # 3. Check whether refresh token has been revoked
        if not await is_refresh_token_usable(jti):
            raise ValueError("Refresh token has been revoked. Please login again.")

        # 4. Validate user ID
        try:
            object_id = ObjectId(user_id)
        except (InvalidId, TypeError):
            raise ValueError("Invalid refresh token payload")

        # 5. Fetch user from MongoDB
        users = get_users_collection()
        user = await users.find_one({"_id": object_id})

        if not user:
            raise ValueError("User not found. Please login again.")

        # 6. Check token version
        current_version = user.get("token_version", 1)

        if token_version != current_version:
            raise ValueError("Session has been revoked. Please login again.")

        # 7. Generate new access token using current database user data
        token_data = {
            "sub": str(user["_id"]),
            "email": user["email"],
            "name": user["name"],
            "token_version": current_version,
        }

        # 8. Replace the refresh token, so a copied one soon stops working
        new_access_token = create_access_token(token_data)
        new_refresh_token = create_refresh_token(token_data, expires_at=payload["exp"])
        await retire_refresh_token(jti, user_id, payload["exp"])

        return {
            "access_token": new_access_token,
            "refresh_token": new_refresh_token,
            "token_type": "bearer",
        }

    except jwt.ExpiredSignatureError:
        raise ValueError("Refresh token has expired. Please login again.")

    except jwt.InvalidTokenError:
        raise ValueError("Invalid refresh token")


async def request_password_reset(email: str) -> None:
    """Create a single-use, expiring password-reset token and email it."""
    users = get_users_collection()
    normalized_email = email.strip().lower()
    user = await users.find_one({"email": normalized_email})

    # Don't reveal whether the email belongs to a registered user.
    if not user:
        return

    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    await users.update_one(
        {"_id": user["_id"]},
        {
            "$set": {
                "password_reset_token_hash": token_hash,
                "password_reset_expires_at": expires_at,
            }
        },
    )

    try:
        await asyncio.to_thread(
            send_password_reset_email,
            normalized_email,
            raw_token,
        )

    except Exception:
        # Do not leave a usable token behind if delivery failed.
        await users.update_one(
            {
                "_id": user["_id"],
                "password_reset_token_hash": token_hash,
            },
            {
                "$unset": {
                    "password_reset_token_hash": "",
                    "password_reset_expires_at": "",
                }
            },
        )
        logger.exception("Password-reset email delivery failed")
        raise


async def reset_password(token: str, new_password: str) -> None:
    """Validate a reset token and update the password exactly once."""
    users = get_users_collection()

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)

    # The expiry condition also prevents reuse of expired tokens.
    user = await users.find_one(
        {
            "password_reset_token_hash": token_hash,
            "password_reset_expires_at": {"$gt": now},
        }
    )

    if not user:
        raise ValueError("The reset link is invalid or has expired.")

    result = await users.update_one(
        {
            "_id": user["_id"],
            "password_reset_token_hash": token_hash,
            "password_reset_expires_at": {"$gt": now},
        },
        {
            # The reset link was emailed, so using it also confirms the address.
            "$set": {"password": hash_password(new_password), "email_verified": True},
            "$inc":{"token_version": 1},
            "$unset": {
                "email_verification_token_hash": "",
                "email_verification_expires_at": "",
                "password_reset_token_hash": "",
                "password_reset_expires_at": "",
            },
        },
    )

    # The conditional update ensures the same token cannot reset the
    # password twice, even if two requests arrive at nearly the same time.
    if result.modified_count != 1:
        raise ValueError("The reset link is invalid or has expired.")
    from nova.auth import login_guard
    await login_guard.clear_failures(user["email"])
