"""Deletes what a chat or an agent leaves behind: attachments, their text, runs and memories."""

from __future__ import annotations

from typing import Any

from nova.files.store import AttachmentStore, agent_knowledge_file_ids
from nova.storage.mongo import get_db
from nova.storage.runtime_store import AgentRuntimeStore


async def _knowledge_in_use(user_id: str, except_agent: str | None = None) -> set[str]:
    """Files that the user's agents still answer from."""
    agents = await get_db()["agents"].find(
        {"user_id": user_id}, {"agent_id": 1, "knowledge_files": 1, "attached_file_ids": 1}
    ).to_list(length=None)
    return {
        file_id
        for agent in agents
        if except_agent is None or str(agent.get("agent_id") or agent.get("_id")) != except_agent
        for file_id in agent_knowledge_file_ids(agent)
    }


async def delete_chat_data(chat_id: str, user_id: str) -> None:
    """Everything the agent runs of this chat stored. The chat document itself is the caller's."""
    db = get_db()
    mine = {"user_id": user_id}
    runs = await db["agent_runs"].find({**mine, "chat_id": chat_id}, {"thread_id": 1}).to_list(length=None)
    threads = {run["thread_id"] for run in runs if run.get("thread_id")}
    if threads:
        # A conversation that another chat continued stays with that chat.
        shared = await db["agent_runs"].find(
            {**mine, "thread_id": {"$in": sorted(threads)}, "chat_id": {"$ne": chat_id}}, {"thread_id": 1}
        ).to_list(length=None)
        threads -= {run["thread_id"] for run in shared}
    if threads:
        in_threads = {**mine, "thread_id": {"$in": sorted(threads)}}
        await _delete_files(await AttachmentStore.ids_where(in_threads), user_id, await _knowledge_in_use(user_id))
        await db["tool_executions"].delete_many(in_threads)
        await AgentRuntimeStore.delete_threads(sorted(threads), user_id)
    await db["agent_runs"].delete_many({**mine, "chat_id": chat_id})


async def delete_agent_data(agent: dict[str, Any], agent_id: str, user_id: str) -> None:
    """Everything stored for a custom agent, except what other agents of the owner still use."""
    db = get_db()
    of_agent = {"agent_id": agent_id, "user_id": user_id}
    file_ids = await AttachmentStore.ids_where(of_agent)
    knowledge = agent_knowledge_file_ids(agent)
    if knowledge:
        file_ids += await AttachmentStore.ids_where({
            "_id": {"$in": knowledge}, "user_id": user_id, "agent_id": {"$in": [None, "", agent_id]},
        })
    await _delete_files(file_ids, user_id, await _knowledge_in_use(user_id, except_agent=agent_id))
    for name in ("agent_runs", "tool_executions"):
        await db[name].delete_many(of_agent)
    for name in ("public_threads", "visitor_sessions"):  # agent IDs are unique, visitors have no user ID
        await db[name].delete_many({"agent_id": agent_id})


async def _delete_files(file_ids: list[str], user_id: str, keep: set[str]) -> None:
    for file_id in dict.fromkeys(file_ids):
        if file_id not in keep:
            await AttachmentStore.delete(file_id, user_id)
