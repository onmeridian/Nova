"""Messages of the Chats page, one document each.

A chat used to keep its messages in its own document, which MongoDB limits to 16 MB. Those messages stay
where they are; every new one goes to `chat_messages` with a number, and reading joins the two.
"""

from __future__ import annotations

from typing import Any

from bson import ObjectId
from pymongo import ReturnDocument

COLLECTION = "chat_messages"


def _of_chat(chat_id: ObjectId, user_id: str) -> dict[str, Any]:
    return {"chat_id": str(chat_id), "user_id": user_id}


async def append(db, chat_id: ObjectId, user_id: str, messages: list[dict], fields: dict) -> bool:
    """Save messages at the end of a chat and set `fields` on it. False when the person has no such chat."""
    chat = await db["chats"].find_one_and_update(
        {"_id": chat_id, "user_id": user_id},
        {"$inc": {"message_seq": len(messages)}, "$set": fields},
        projection={"message_seq": 1},
        return_document=ReturnDocument.AFTER,
    )
    if chat is None:
        return False
    first = int(chat["message_seq"]) - len(messages)
    await db[COLLECTION].insert_many([
        {**_of_chat(chat_id, user_id), "seq": first + index, "message": message}
        for index, message in enumerate(messages)
    ])
    return True


async def _stored(db, chat_id: ObjectId, user_id: str, projection: dict | None = None) -> list[dict]:
    # Sorted here: Cosmos DB refuses to sort on a field without an index
    found = await db[COLLECTION].find(_of_chat(chat_id, user_id), projection).to_list(length=None)
    return sorted(found, key=lambda item: item["seq"])


async def read(db, chat: dict) -> list[dict]:
    """All messages of a chat document, oldest first."""
    stored = await _stored(db, chat["_id"], chat["user_id"])
    return [*(chat.get("messages") or []), *(item["message"] for item in stored)]


async def remove_last(db, chat_id: ObjectId, user_id: str, count: int, now: str) -> bool:
    """Take the newest messages away. False when the person has no such chat."""
    mine = {"_id": chat_id, "user_id": user_id}
    result = await db["chats"].update_one(mine, {"$set": {"updated_at": now}})
    if result.matched_count == 0:
        return False
    newest = (await _stored(db, chat_id, user_id, {"seq": 1}))[-count:]
    if newest:
        await db[COLLECTION].delete_many({"_id": {"$in": [item["_id"] for item in newest]}})
    for _ in range(count - len(newest)):
        await db["chats"].update_one(mine, {"$pop": {"messages": 1}})
    return True


async def counts(db, chats: list[dict], user_id: str) -> dict[str, int]:
    """How many messages each of these chats has, by chat ID."""
    ids = [str(chat["_id"]) for chat in chats]
    totals = {str(chat["_id"]): len(chat.get("messages") or []) for chat in chats}
    if ids:
        async for item in db[COLLECTION].find({"user_id": user_id, "chat_id": {"$in": ids}}, {"chat_id": 1}):
            totals[item["chat_id"]] += 1
    return totals


async def delete_all(db, chat_id: ObjectId, user_id: str) -> None:
    await db[COLLECTION].delete_many(_of_chat(chat_id, user_id))
