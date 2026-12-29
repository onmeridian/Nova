from datetime import datetime, timedelta, timezone

from nova.storage.mongo import get_revoked_tokens_collection


async def revoke_token(jti: str, user_id: str, exp: int) -> None:
    """
    Store a revoked access token in MongoDB.
    The record remains until the token expires.
    """

    now = int(datetime.now(timezone.utc).timestamp())
    remaining_seconds = exp - now

    if remaining_seconds <= 0:
        return

    collection = get_revoked_tokens_collection()

    await collection.update_one(
        {"jti": jti},
        {
            "$setOnInsert": {
                "jti": jti,
                "user_id": user_id,
                "expires_at": datetime.fromtimestamp(
                    exp, tz=timezone.utc
                ),
                "revoked_at": datetime.now(timezone.utc),
            },
            # A sign-out also ends the short overlap of a replaced token
            "$unset": {"rotated_at": ""},
        },
        upsert=True,
    )


async def is_token_revoked(jti: str) -> bool:
    """
    Check whether a JWT has been revoked.
    """

    collection = get_revoked_tokens_collection()

    revoked_token = await collection.find_one(
        {"jti": jti},
        {"_id": 1},
    )

    return revoked_token is not None


# Tabs share one refresh token and can renew at the same moment, and a reply can get
# lost on the way. A replaced token therefore keeps working for a moment.
ROTATION_OVERLAP = timedelta(seconds=60)


async def retire_refresh_token(jti: str, user_id: str, exp: int) -> None:
    """Mark a refresh token as replaced. Using it again does not extend its overlap."""
    now = datetime.now(timezone.utc)
    await get_revoked_tokens_collection().update_one(
        {"jti": jti},
        {
            "$setOnInsert": {
                "jti": jti,
                "user_id": user_id,
                "expires_at": datetime.fromtimestamp(exp, tz=timezone.utc),
                "revoked_at": now,
                "rotated_at": now,
            }
        },
        upsert=True,
    )


async def is_refresh_token_usable(jti: str) -> bool:
    record = await get_revoked_tokens_collection().find_one({"jti": jti}, {"rotated_at": 1})
    if record is None:
        return True
    rotated_at = record.get("rotated_at")
    if rotated_at is None:
        return False
    if rotated_at.tzinfo is None:
        rotated_at = rotated_at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - rotated_at < ROTATION_OVERLAP
