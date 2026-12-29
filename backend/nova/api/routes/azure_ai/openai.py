"""
routers/openai.py
OpenAI chat completion endpoint.
"""
import asyncio
from typing import Optional, List

from fastapi import APIRouter, HTTPException, Depends, Request, Response
from pydantic import BaseModel, Field

from nova.files.validation import validate_message_filenames
from nova.files.normalizer import IngestionRejected, InputNormalizer
from nova.files.retrieval import document_context
from nova.files.store import AttachmentStore

from nova.llm.openai_service import generate_chat_completion
from nova.llm.catalog import company_models
from nova.llm.context import ModelCallError, use_model
from nova.llm.policy import ModelUnavailable, model_for_request
from nova.auth.rate_limiter import AuthenticatedRateLimiter
from nova.auth.quota import enforce_daily_quota
from nova.security.general_chat import conversation, check_output, reject, suspicious
from nova.settings import settings
from nova.storage.usage_counter import increment_hit_count
from nova.auth.dependencies import get_current_user
from nova.observability.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(
    prefix="/api/openai",
    tags=["OpenAI"]
)


class OpenAIMessage(BaseModel):
    role: str
    content: str
    images: Optional[List[str]] = None


class OpenAIChatRequest(BaseModel):
    messages: List[OpenAIMessage]
    model: Optional[str] = None
    file_ids: List[str] = Field(default_factory=list, max_length=InputNormalizer.MAX_ATTACHMENTS_PER_REQUEST)
    previous_file_ids: List[str] = Field(default_factory=list, max_length=InputNormalizer.MAX_ATTACHMENTS_PER_REQUEST)


class OpenAIChatResponse(BaseModel):
    response: str
    status: str = "success"


def _company_wanted(name: Optional[str]) -> Optional[str]:
    """A deployment name from the client only counts if it is a company model."""
    return next((m.id for m in company_models() if name in (m.id, m.name)), None)


async def chat_quota(
    request: OpenAIChatRequest,
    response: Response,
    current_user: dict = Depends(get_current_user),
) -> None:
    """The shared daily limit. A person's own key is theirs to spend."""
    try:
        model = await model_for_request(str(current_user["_id"]), _company_wanted(request.model))
    except ModelUnavailable:
        return  # nothing will run: the route answers 409 and no query is used up
    if model is None or model.source != "own":
        await enforce_daily_quota(current_user, response=response)


@router.post(
    "/chat",
    response_model=OpenAIChatResponse,
    dependencies=[
        Depends(
            AuthenticatedRateLimiter(
                limit=settings.RATE_LIMIT_AI_SERVICE_PER_MINUTE,
                window_seconds=60,
                scope="openai_chat",
            )
        ),
        Depends(chat_quota),
    ],
)
async def chat_completion(
    request: OpenAIChatRequest,
    current_user: dict = Depends(get_current_user),
    http_request: Request = None,
):
    logger.info("Chat completion requested", extra={"user_id": current_user["_id"]})
    try:
        uid = current_user["_id"]
        try:
            chosen = await model_for_request(str(uid), _company_wanted(request.model))
        except ModelUnavailable as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        messages_data = await conversation(request.messages, uid)
        latest_user_content = request.messages[-1].content

        ids = list(dict.fromkeys(request.file_ids or request.previous_file_ids))
        context = ""
        if ids:
            owner = current_user["_id"]
            files = await AttachmentStore.get_many(ids, owner)
            if request.file_ids and len(files) != len(ids):
                raise HTTPException(status_code=404, detail="Attachment unavailable")
            if any((f.get("safety") or {}).get("injection_severity") in ("medium", "high")
                   for f in files):
                await reject(uid, "attachment_injection")
            if request.file_ids and len(InputNormalizer.usable_attachments(files)) != len(ids):
                raise HTTPException(status_code=422, detail="Could not extract attachment text")
            if request.file_ids:
                validate_message_filenames(files)
            with use_model(chosen):  # how much text fits depends on the model
                context = await document_context(latest_user_content or "", files, owner)
            if request.file_ids and not context:
                raise HTTPException(status_code=422, detail="No readable attachment text")

        if context:
            if suspicious(context):
                await reject(uid, "attachment_injection")
            messages_data[0]["content"] += (
                " For document questions cite filenames and available pages, use only supplied "
                "evidence and acknowledge missing or incomplete coverage."
            )
            messages_data.insert(-1, {"role": "user", "content": context})

        # Call generate_chat_completion and abort promptly if the client disconnects
        with use_model(chosen):  # the task copies the context
            gen_task = asyncio.create_task(generate_chat_completion(messages=messages_data))
        while not gen_task.done():
            if http_request is not None and await http_request.is_disconnected():
                gen_task.cancel()
                try:
                    await gen_task
                except asyncio.CancelledError:
                    pass
                await increment_hit_count(current_user["_id"], "openai", tokens=0)
                raise HTTPException(status_code=499, detail="Request cancelled by client")
            done, _ = await asyncio.wait({gen_task}, timeout=0.25)
            if done:
                break

        response_content, usage = await gen_task

        # Track usage with tokens
        token_count = usage.total_tokens if usage else 0
        await increment_hit_count(current_user["_id"], "openai", tokens=token_count)

        await check_output(response_content, uid, latest_user_content)
        return OpenAIChatResponse(response=response_content)
    except IngestionRejected as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc
    except HTTPException:
        raise
    except ModelCallError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except Exception as e:
        if str(e).startswith("Local model"):
            # Ollama is the default and is not running: something the person can fix
            raise HTTPException(status_code=409, detail=(
                f"{e}. Add your own API key under Settings > Models, then set it as the Chats default and start a new chat, "
                "or start Ollama."
            )) from None
        logger.error(f"Chat completion failed: {str(e)}", exc_info=True, extra={"status_code": 500})
        raise HTTPException(status_code=500, detail="Chat completion failed") from e
