"""Driver tokens: let a local driver join one session without the user's sign-in token.

A driver token names one session and its owner, is signed with the server's
JWT secret, and expires after 12 hours. It is not accepted anywhere else.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt

from nova.settings import settings

DRIVER_TOKEN_TTL = timedelta(hours=12)
TOKEN_TYPE = "nova_code_driver"


def issue_driver_token(session_id: str, user_id: str) -> str:
    claims = {"typ": TOKEN_TYPE, "sid": session_id, "sub": str(user_id),
              "exp": datetime.now(timezone.utc) + DRIVER_TOKEN_TTL}
    return jwt.encode(claims, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def verify_driver_token(token: str, session_id: str) -> Optional[str]:
    """The owner's user id if the token is a live driver token for this session."""
    if not token:
        return None
    try:
        claims = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except jwt.PyJWTError:
        return None
    if claims.get("typ") != TOKEN_TYPE or claims.get("sid") != session_id or not claims.get("sub"):
        return None
    return str(claims["sub"])
