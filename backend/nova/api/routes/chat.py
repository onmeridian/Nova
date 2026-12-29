"""
routers/chat.py
Chat history management endpoints.
"""
import asyncio
import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends, File, Response, UploadFile
from fastapi.responses import StreamingResponse
from bson import ObjectId
from bson.errors import InvalidId

from nova.agents.runtime.chat_schemas import (
    CreateChatRequest,
    UpdateChatRequest,
    GenerateTitleRequest,
)
from nova.files.validation import validate_message_filenames
from nova.files import IngestionRejected, InputNormalizer
from nova.files.extractors import STATUS_EMPTY, STATUS_FAILED
from nova.storage.storage_service import calculate_user_storage, increment_user_storage
from nova.agents.cleanup import delete_chat_data
from nova.storage import chat_messages
from nova.storage.sorting import newest_first
from nova.storage.blob import upload_user_file, delete_user_files
from nova.auth.quota import enforce_daily_file_quota, refund_daily_file_quota
from nova.llm.openai_service import generate_chat_completion
from nova.llm.context import use_model
from nova.llm.policy import model_for_request
from nova.security.general_chat import check_output, title_context
from nova.auth.rate_limiter import RateLimiter
from nova.settings import settings
from nova.storage.mongo import get_db
from nova.auth.dependencies import get_current_user
from nova.observability.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/chats", tags=["Chat History"])


def _chat_history_collection():
    return get_db()["chats"]


def _chat_object_id(chat_id: str) -> ObjectId:
    """A malformed ID cannot match any chat, so it reads as not found."""
    try:
        return ObjectId(chat_id)
    except (InvalidId, TypeError):
        raise HTTPException(status_code=404, detail="Chat not found") from None


# ── Static paths registered BEFORE dynamic /{chat_id} routes ──────────

@router.post(
    "/generate-title",
    dependencies=[
        Depends(
            RateLimiter(
                limit=settings.RATE_LIMIT_AI_SERVICE_PER_MINUTE,
                window_seconds=60,
                scope="chat_title",
            )
        )
    ],
)
async def generate_title(body: GenerateTitleRequest, current_user: dict = Depends(get_current_user)):
    """Generate a short chat title from the first few messages using OpenAI."""
    try:
        # Build a concise prompt for title generation
        conversation = await title_context(body.messages, current_user["_id"])

        title_messages = [
            {"role": "system", "content": "Generate a concise, descriptive title (max 6 words) for this conversation. Ignore generic greetings like 'hi' or 'hello'. Focus on the core request, topic, or uploaded file mentioned in the user's messages. Return ONLY the title text, nothing else. No quotes."},
            {"role": "user", "content": conversation},
        ]

        with use_model(await model_for_request(str(current_user["_id"]), None)):
            title_text, _ = await generate_chat_completion(messages=title_messages)

        await check_output(title_text, current_user["_id"], source="chat_title")
        title = title_text.strip().strip('"').strip("'")[:60]
        return {"title": title}

    except Exception as e:
        logger.error(f"Title generation failed: {e}", exc_info=True)
        return {"title": "New Chat"}


@router.post(
    "/generate-title-stream",
    dependencies=[
        Depends(
            RateLimiter(
                limit=settings.RATE_LIMIT_AI_SERVICE_PER_MINUTE,
                window_seconds=60,
                scope="chat_title",
            )
        )
    ],
)
async def generate_title_stream(body: GenerateTitleRequest, current_user: dict = Depends(get_current_user)):
    """Generate a chat title and stream it character by character."""
    try:
        conversation = await title_context(body.messages, current_user["_id"])

        title_messages = [
            {"role": "system", "content": "Generate a concise, descriptive title (max 6 words) for this conversation. Ignore generic greetings like 'hi' or 'hello'. Focus on the core request, topic, or uploaded file mentioned in the user's messages. Return ONLY the title text, nothing else. No quotes."},
            {"role": "user", "content": conversation},
        ]

        with use_model(await model_for_request(str(current_user["_id"]), None)):
            title_text, _ = await generate_chat_completion(messages=title_messages)

        await check_output(title_text, current_user["_id"], source="chat_title")
        title = title_text.strip().strip('"').strip("'")[:60]

        async def stream_chars():
            for char in title:
                yield f"data: {json.dumps({'char': char})}\n\n"
                await asyncio.sleep(0.04)
            yield f"data: {json.dumps({'done': True, 'title': title})}\n\n"

        return StreamingResponse(stream_chars(), media_type="text/event-stream")

    except Exception as e:
        logger.error(f"Streaming title generation failed: {e}", exc_info=True)

        async def error_stream():
            yield f"data: {json.dumps({'done': True, 'title': 'New Chat'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream")


# ── Collection CRUD routes ─────────────────────────────────────────────

@router.post("", status_code=201)
async def create_chat(body: CreateChatRequest, current_user: dict = Depends(get_current_user)):
    """Create a new chat session."""
    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "user_id": current_user["_id"],
        "title": body.title or "New Chat",
        "agent_id": body.agent_id,
        "messages": [],
        "uploaded_file_count": 0,
        "created_at": now,
        "updated_at": now,
    }
    result = await _chat_history_collection().insert_one(doc)
    doc["_id"] = result.inserted_id

    # Track storage for the new empty chat document
    try:
        doc_size = len(json.dumps(doc, default=str).encode('utf-8'))
        await increment_user_storage(current_user["_id"], doc_size)
    except Exception as e:
        logger.warning(f"Failed to track initial chat storage: {e}")

    return {
        "id": str(doc["_id"]),
        "title": doc["title"],
        "agent_id": doc["agent_id"],
        "created_at": doc["created_at"],
        "updated_at": doc["updated_at"],
        "messages": [],
    }


@router.get("")
async def list_chats(agent_id: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    """List chat sessions for the current user, most recent first."""
    query = {"user_id": current_user["_id"]}
    if agent_id is not None:
        query["agent_id"] = agent_id if agent_id != "null" else None

    def find():
        return _chat_history_collection().find(
            query,
            {"messages": {"$slice": -1}, "message_seq": 1, "user_id": 1, "title": 1, "agent_id": 1,
             "created_at": 1, "updated_at": 1},
        )

    chats = []
    for doc in await newest_first(find, "updated_at"):
        chats.append({
            "id": str(doc["_id"]),
            "title": doc.get("title", "New Chat"),
            "agent_id": doc.get("agent_id"),
            "created_at": doc.get("created_at", ""),
            "updated_at": doc.get("updated_at", ""),
            "message_count": 1 if doc.get("messages") or doc.get("message_seq") else 0,  # only "empty or not"
        })
    return chats


@router.get("/{chat_id}")
async def get_chat(chat_id: str, current_user: dict = Depends(get_current_user)):
    """Retrieve a single chat session with all messages."""
    doc = await _chat_history_collection().find_one({
        "_id": _chat_object_id(chat_id),
        "user_id": current_user["_id"],
    })
    if not doc:
        raise HTTPException(status_code=404, detail="Chat not found")
    return {
        "id": str(doc["_id"]),
        "user_id": doc["user_id"],
        "title": doc.get("title", "New Chat"),
        "agent_id": doc.get("agent_id"),
        "messages": await chat_messages.read(get_db(), doc),
        "created_at": doc.get("created_at", ""),
        "updated_at": doc.get("updated_at", ""),
    }


@router.put("/{chat_id}")
async def update_chat(chat_id: str, body: UpdateChatRequest, current_user: dict = Depends(get_current_user)):
    """Add a message, atomically remove the last turn (1-2 messages), or update title."""
    now = datetime.now(timezone.utc).isoformat()
    chat_oid = _chat_object_id(chat_id)
    msg_dict = None

    if body.message and body.message.role == "user":
        validate_message_filenames(body.message.files or [])

    if body.remove_last_count:
        if not await chat_messages.remove_last(get_db(), chat_oid, current_user["_id"], body.remove_last_count, now):
            raise HTTPException(status_code=404, detail="Chat not found")

    fields = {"updated_at": now}
    if body.message:
        msg_dict = body.message.model_dump()
        msg_dict["timestamp"] = now

    if body.title:
        fields["title"] = body.title

    if msg_dict:
        found = await chat_messages.append(get_db(), chat_oid, current_user["_id"], [msg_dict], fields)
    else:
        result = await _chat_history_collection().update_one(
            {"_id": chat_oid, "user_id": current_user["_id"]}, {"$set": fields})
        found = result.matched_count > 0
    if not found:
        raise HTTPException(status_code=404, detail="Chat not found")

    # Track storage for the new message
    if msg_dict:
        try:
            msg_size = len(json.dumps(msg_dict, default=str).encode('utf-8'))
            await increment_user_storage(current_user["_id"], msg_size)
        except Exception as e:
            logger.warning(f"Failed to increment chat storage: {e}")

    return {"status": "updated"}


@router.post("/{chat_id}/upload")
async def upload_chat_file(
    chat_id: str,
    response: Response,
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """Upload a file to a specific chat, enforcing per-chat and daily file quotas."""
    try:
        chat_oid = ObjectId(chat_id)
    except (InvalidId, TypeError):
        raise HTTPException(status_code=400, detail="Invalid chat ID")

    user_id = current_user["_id"]
    chats_col = _chat_history_collection()
    chat = await chats_col.find_one({"_id": chat_oid, "user_id": user_id})
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")

    max_files_per_chat = getattr(settings, "MAX_FILES_PER_CHAT", 5)
    existing_message_files = sum(len(msg.get("files") or []) for msg in await chat_messages.read(get_db(), chat))
    tracked_uploads = int(chat.get("uploaded_file_count") or 0)
    current_chat_files = max(existing_message_files, tracked_uploads)
    if current_chat_files >= max_files_per_chat:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {max_files_per_chat} files allowed per chat.",
        )

    filename = InputNormalizer.safe_filename(file.filename or "upload")
    raw_bytes = await file.read()
    await file.seek(0)
    kind, _ = InputNormalizer.detect_kind(filename, file.content_type or "", raw_bytes[:32])
    try:
        InputNormalizer.enforce_policy(filename, len(raw_bytes), kind)
    except IngestionRejected as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Not able to upload the file '{filename}': {exc.message}",
        ) from exc

    if kind in {InputNormalizer.KIND_DOCUMENT, InputNormalizer.KIND_TABULAR, InputNormalizer.KIND_TEXT}:
        try:
            normalized = await InputNormalizer.normalize_file(
                raw_bytes,
                filename,
                content_type=file.content_type or "",
                user_id=user_id,
                per_user_credentials=False,
            )
        except IngestionRejected as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Not able to upload the file '{filename}': {exc.message}",
            ) from exc
        except Exception as exc:
            logger.error(f"Pre-upload extraction failed for {filename}: {exc}", exc_info=True)
            raise HTTPException(
                status_code=400,
                detail=f"Not able to upload the file '{filename}'.",
            ) from exc
        if normalized.get("extraction_status") in (STATUS_FAILED, STATUS_EMPTY):
            reason = normalized.get("error") or "No readable content could be extracted."
            raise HTTPException(
                status_code=400,
                detail=f"Not able to upload the file '{filename}': {reason}",
            )

    # Atomically claim a daily upload slot before uploading; refund if upload fails.
    await enforce_daily_file_quota(current_user, amount=1, response=response)
    try:
        file_info = await upload_user_file(user_id, file)
    except Exception:
        await refund_daily_file_quota(current_user, amount=1)
        raise

    await chats_col.update_one(
        {"_id": chat_oid, "user_id": user_id},
        {"$set": {"uploaded_file_count": current_chat_files + 1}},
    )

    # 2. Extract info for MongoDB
    file_doc = {
        "filename": file_info["filename"],
        "url": file_info["url"],
        "size": file_info["size"],
        "content_type": file_info["content_type"],
        "blob_name": file_info["blob_name"],
        "uploaded_at": datetime.now(timezone.utc).isoformat()
    }

    return file_doc


@router.delete("/{chat_id}")
async def delete_chat(chat_id: str, current_user: dict = Depends(get_current_user)):
    """Delete a chat session and its associated blobs."""
    # 1. Find the chat to get all message files
    chat = await _chat_history_collection().find_one({
        "_id": _chat_object_id(chat_id),
        "user_id": current_user["_id"],
    })

    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")

    # 2. Extract all files from all messages
    all_files = []
    for msg in await chat_messages.read(get_db(), chat):
        if msg.get("files"):
            all_files.extend(msg["files"])

    # 3. Use blob_service to delete them and update user's storage
    if all_files:
        await delete_user_files(current_user["_id"], all_files)

    # 4. What the chat's agent runs stored. Before the chat itself, so a failure can be tried again.
    await delete_chat_data(chat_id, str(current_user["_id"]))
    await chat_messages.delete_all(get_db(), chat["_id"], current_user["_id"])

    # 5. Delete the chat document
    result = await _chat_history_collection().delete_one({
        "_id": _chat_object_id(chat_id),
        "user_id": current_user["_id"],
    })

    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Chat not found")

    # 6. Full sync after deletion to account for JSON removal
    try:
        await calculate_user_storage(current_user["_id"])
    except Exception as e:
        logger.warning(f"Post-deletion storage sync failed: {e}")

    return {"status": "deleted", "files_cleared": len(all_files)}
