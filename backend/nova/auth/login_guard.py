"""Makes people wait longer after each wrong password.

Kept in the database, so a restart or a second backend copy does not forget it. One counter is for an
account from one address, a more patient one for the account from anywhere, so a stranger guessing
elsewhere rarely slows down the owner.
"""

from __future__ import annotations

import hashlib
import math
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument

from nova.storage.mongo import get_db

FIRST_WAIT_SECONDS = 60
LONGEST_WAIT_SECONDS = 15 * 60
FREE_TRIES_HERE = 5
FREE_TRIES_ANYWHERE = 20
FORGET_AFTER = timedelta(hours=24)


def _collection():
    return get_db()["login_failures"]


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _account(email: str) -> str:
    return _hash(email.strip().lower())


def _keys(email: str, client_ip: str) -> list[tuple[str, int]]:
    account = _account(email)
    return [(_hash(f"{account}|{client_ip}"), FREE_TRIES_HERE), (account, FREE_TRIES_ANYWHERE)]


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _wait(count: int, free_tries: int) -> int:
    if count < free_tries:
        return 0
    return min(FIRST_WAIT_SECONDS * 2 ** min(count - free_tries, 10), LONGEST_WAIT_SECONDS)


async def seconds_to_wait(email: str, client_ip: str) -> int:
    """How long this account must wait before the next try; 0 when it may try now."""
    now, longest = datetime.now(timezone.utc), 0
    for key, free_tries in _keys(email, client_ip):
        record = await _collection().find_one({"_id": key})
        if record:
            until = _utc(record["last_failed_at"]) + timedelta(seconds=_wait(record["count"], free_tries))
            longest = max(longest, math.ceil((until - now).total_seconds()))
    return longest


async def record_failure(email: str, client_ip: str) -> None:
    now = datetime.now(timezone.utc)
    for key, _ in _keys(email, client_ip):
        record = await _collection().find_one_and_update(
            {"_id": key},
            {"$inc": {"count": 1}, "$set": {"last_failed_at": now},
             "$setOnInsert": {"first_failed_at": now, "account": _account(email)}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        if now - _utc(record["first_failed_at"]) > FORGET_AFTER:
            await _collection().update_one({"_id": key}, {"$set": {"count": 1, "first_failed_at": now}})


async def clear_failures(email: str) -> None:
    """After the right password or a password reset."""
    await _collection().delete_many({"account": _account(email)})
