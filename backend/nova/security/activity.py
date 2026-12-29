"""Durable, metadata-only records of security signals. No prompts or secrets."""
import asyncio
import logging
from datetime import datetime, timezone

from bson import ObjectId

logger = logging.getLogger(__name__)


async def ensure_activity_indexes():
    from nova.storage.mongo import get_db
    for key in ("user_id", "registered_email", "created_at"):
        try:
            await get_db()["security_activity_logs"].create_index(key)
        except Exception:
            logger.warning("Security activity index unavailable: %s", key)


async def record_activity(event, user_id, *, source, severity="medium", action="blocked",
                          agent_id=None, trace_id=None, file_id=None):
    """Keep the original guardrail decision even if Mongo is unavailable."""
    from nova.storage.mongo import get_db, get_users_collection

    uid = str(user_id or "")
    doc = {
        "created_at": datetime.now(timezone.utc), "event_type": event,
        "user_id": uid or None, "registered_email": None,
        "source": source, "severity": severity, "action": action,
        "agent_id": str(agent_id) if agent_id else None,
        "trace_id": str(trace_id)[:128] if trace_id else None,
        "file_id": str(file_id) if file_id else None,
    }
    if ObjectId.is_valid(uid):
        try:
            user = await asyncio.wait_for(get_users_collection().find_one(
                {"_id": ObjectId(uid)}, {"email": 1}), timeout=2)
            doc["registered_email"] = (user or {}).get("email")
        except Exception:
            logger.warning("Security activity account lookup failed")
    try:
        await asyncio.wait_for(get_db()["security_activity_logs"].insert_one(doc), timeout=3)
    except Exception:
        logger.error("Security activity write failed: event=%s source=%s", event, source)
