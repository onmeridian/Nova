"""Nova Code sessions: REST endpoints and the two-way session WebSocket.

A session has one owner. The UI and the driver join the same session over
/api/code/ws/{session_id}?role=ui|driver. The first frame must be `hello`
with the last seq the client saw; the server answers `welcome`, replays what
was missed, then relays frames between the roles through the session hub.
"""

import asyncio
import logging
import secrets
import time
from collections import OrderedDict
from contextlib import suppress
from typing import Literal

import redis
from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field, field_validator

from nova.api.ws_auth import POLICY_VIOLATION, authenticate_websocket, origin_allowed
from nova.auth.dependencies import get_current_user
from nova.code import attachments
from nova.code import connectors as connectors_mod
from nova.code.models import as_model_id, default_model, model_label, usable_models
from nova.code.driver_tokens import DRIVER_TOKEN_TTL, issue_driver_token, verify_driver_token
from nova.code.protocol import PROTOCOL_VERSION, Envelope, MessageType, ProtocolError, parse_frame
from nova.code.runtime import LIVE_UNAVAILABLE, SessionRuntime, SideRefused, replay_events
from nova.code.skill_store import get_skill_store
from nova.code.skills import MAX_SKILLS, library, problem_with
from nova.code.sessions import CodeSession, RoleTaken, SessionLimitReached, hub
from nova.code.store import SessionRecord, get_store, title_from
from nova.llm.context import ModelCallError
from nova.llm.tool_calling import ToolCallingUnavailable
from nova.tools.catalog.capability_catalog import CapabilityCatalogError
from nova.llm.policy import ModelUnavailable
from nova.settings import settings
from nova.storage.redis import redis_available, redis_enabled

logger = logging.getLogger(__name__)
router = APIRouter()

HELLO_TIMEOUT_SECONDS = 10
QUEUE_SIZE = 256
# Close code for a socket that fell too far behind: the client reconnects with
# its last seq and the replay buffer fills the gap, so nothing is lost.
TRY_AGAIN_LATER = 1013
SERVICE_RESTART = 1012  # reconnect now: the session will be restored from the store
# Close code when a session already has its driver: two would both apply every edit.
DRIVER_ALREADY_CONNECTED = 4409
# How often a page socket checks that the turn it was told about still has a copy running it.
LOST_TURN_CHECK_SECONDS = 10
LIVE_CHECK_CACHE_SECONDS = 2
_live_checked: list[float] = [0.0, 1.0]  # [when, ok]

# What each role may send, and who receives it once stored.
ROLE_SENDS: dict[str, dict[MessageType, str]] = {
    "ui": {
        MessageType.USER_MESSAGE: "ui",
        MessageType.APPROVAL_DECISION: "ui",
        MessageType.RUN_CANCEL: "all",
        MessageType.TOOL_REQUEST: "driver",
        MessageType.TOOL_CANCEL: "driver",
        MessageType.CODE_REWIND_PLAN: "ui",
        MessageType.CODE_REWIND: "ui",
        MessageType.CODE_COMMIT_SUGGEST: "ui",
    },
    "driver": {
        MessageType.TOOL_OUTPUT: "ui",
        MessageType.TOOL_RESULT: "ui",
        MessageType.FS_EVENT: "ui",
    },
}


_runtime: SessionRuntime | None = None

# The page may ask the driver for these directly (its own saves and commands: no approval).
PAGE_OPS = frozenset({"list_dir", "read_file", "write_file", "run_command",
                      "git.status", "git.file_versions", "git.diff", "git.stage", "git.unstage", "git.commit",
                      "git.branches", "git.switch", "git.create_branch", "git.push", "git.remote", "git.init",
                      "nova.workspace_read", "nova.workspace_write", "nova.list"})
PAGE_CALL_PREFIX = "ui-"
MAX_CALL_ID = 100
MAX_TRACKED_PAGE_CALLS = 500
# session id -> page call id -> op, so the driver's answers can be kept out of replay
_page_calls: dict[str, OrderedDict[str, str]] = {}


def _page_request_problem(env: Envelope) -> str | None:
    p = env.payload
    call_id = p.get("call_id")
    if not isinstance(call_id, str) or not call_id.startswith(PAGE_CALL_PREFIX) or len(call_id) > MAX_CALL_ID:
        return f"call_id must be a string starting {PAGE_CALL_PREFIX!r}, at most {MAX_CALL_ID} characters."
    if env.type == MessageType.TOOL_REQUEST and p.get("op") not in PAGE_OPS:
        return f"The page may only ask for: {', '.join(sorted(PAGE_OPS))}."
    return None


def _remember_page_call(session_id: str, call_id: str, op: str) -> None:
    calls = _page_calls.setdefault(session_id, OrderedDict())
    calls[call_id] = op
    while len(calls) > MAX_TRACKED_PAGE_CALLS:
        calls.popitem(last=False)


def _keep_for_replay(session_id: str, env: Envelope, role: str) -> bool:
    """File traffic between the page and the driver stays out of the replay buffer; a command's end does not."""
    if role == "ui":
        return env.type not in (MessageType.TOOL_REQUEST, MessageType.TOOL_CANCEL,
                                MessageType.CODE_REWIND_PLAN, MessageType.CODE_REWIND,
                                MessageType.CODE_COMMIT_SUGGEST)
    call_id = env.payload.get("call_id")
    if not (isinstance(call_id, str) and call_id.startswith(PAGE_CALL_PREFIX)):
        return True
    if env.type == MessageType.TOOL_OUTPUT:
        return False
    if env.type == MessageType.TOOL_RESULT:
        op = _page_calls.get(session_id, {}).pop(call_id, None)
        return op == "run_command"
    return True


def get_runtime() -> SessionRuntime:
    """The agent runtime for the current hub (tests swap the hub)."""
    global _runtime
    if _runtime is None or _runtime.hub is not hub:
        _runtime = SessionRuntime(hub)
        hub.add_remove_listener(lambda sid: _page_calls.pop(sid, None))
    return _runtime


async def load_session(session_id: str, owner_id: str) -> CodeSession | None:
    """The owner's session: live in the hub, or brought back from the store after a restart."""
    session = hub.get(session_id, owner_id)
    if session is not None or not session_id.startswith("cs_") or len(session_id) > 100:
        return session
    store = get_store()
    record = await store.get_session(session_id, owner_id)
    if record is None:
        return None
    turns = await store.list_turns(session_id)
    live = hub.get(session_id, owner_id)  # another request may have restored it meanwhile
    if live is not None:
        return live
    events, hidden = replay_events(session_id, turns, max_events=hub.buffer_events, max_bytes=hub.buffer_bytes)
    session = hub.restore(CodeSession(id=record.id, owner_id=record.owner_id, workspace=record.workspace,
                                      mode=record.mode, created=record.created_at, model=record.model or ""),
                          events, hidden)
    get_runtime().load_history(session_id, turns)
    return session


def _live() -> bool:
    """With REDIS_URL set, whether Redis answers (checked at most every 2 s). Always True without Redis."""
    if not redis_enabled():
        return True
    now = time.monotonic()
    if now - _live_checked[0] > LIVE_CHECK_CACHE_SECONDS:
        _live_checked[:] = [now, 1.0 if redis_available() else 0.0]
    return bool(_live_checked[1])


def _require_enabled() -> None:
    if not settings.NOVA_CODE_ENABLED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    if not _live():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail={"code": "live_unavailable", "message": LIVE_UNAVAILABLE, "retryable": True})


@router.get("/api/code/health")
async def code_health():
    if not settings.NOVA_CODE_ENABLED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    if not redis_enabled():
        return {"redis": "off"}
    return {"redis": "ok" if redis_available() else "down"}


class CreateSessionRequest(BaseModel):
    workspace: str = Field(max_length=300)
    mode: Literal["plan", "act"] = "act"
    model: str | None = Field(default=None, max_length=200)

    @field_validator("workspace")
    @classmethod
    def strip_workspace(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("workspace is required")
        return value


@router.post("/api/code/sessions", status_code=status.HTTP_201_CREATED)
async def create_session(body: CreateSessionRequest, current_user: dict = Depends(get_current_user)):
    _require_enabled()
    model = await _allowed_model(str(current_user["_id"]), body.model) if body.model else ""
    try:
        session = hub.create(str(current_user["_id"]), body.workspace, body.mode, model)
    except SessionLimitReached as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from None
    await get_store().save_session(SessionRecord(id=session.id, owner_id=session.owner_id, workspace=session.workspace,
                                                 mode=session.mode, created_at=session.created,
                                                 last_active=session.created, model=session.model))
    return {"session_id": session.id, "ws_path": f"/api/code/ws/{session.id}", "protocol": PROTOCOL_VERSION}


@router.get("/api/code/sessions")
async def list_sessions(current_user: dict = Depends(get_current_user)):
    """The owner's most recent sessions (last 7 days), newest first."""
    _require_enabled()
    records = await get_store().list_sessions(str(current_user["_id"]))
    fallback = await default_model(str(current_user["_id"]))
    return {"sessions": [{"session_id": r.id, "workspace": r.workspace, "mode": r.mode,
                          "last_active": r.last_active.isoformat(), "turn_count": r.turn_count,
                          "model": as_model_id(r.model) or fallback,
                          "title": r.title, "running": hub.turn_locked(r.id),
                          "driver_connected": hub.has_role(r.id, "driver")} for r in records]}


@router.get("/api/code/models")
async def list_models(current_user: dict = Depends(get_current_user)):
    """The person's models that can use tools, and their default."""
    _require_enabled()
    user_id = str(current_user["_id"])
    return {"models": await usable_models(user_id), "default": await default_model(user_id)}


async def _allowed_model(user_id: str, wanted: str) -> str:
    model_id = as_model_id(wanted)
    if model_id not in {m["id"] for m in await usable_models(user_id)}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Pick one of the configured models.")
    return model_id


@router.post("/api/code/sessions/{session_id}/images", status_code=status.HTTP_201_CREATED)
async def upload_image(session_id: str, file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    """A pasted screenshot; the next message refers to it by id."""
    _require_enabled()
    user_id = str(current_user["_id"])
    if await load_session(session_id, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    data = await file.read(attachments.MAX_IMAGE_BYTES + 1)
    try:
        image_id = await asyncio.to_thread(attachments.save_image, user_id, session_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    return {"image_id": image_id}


@router.get("/api/code/sessions/{session_id}/images/{image_id}")
async def get_image(session_id: str, image_id: str, current_user: dict = Depends(get_current_user)):
    _require_enabled()
    found = await asyncio.to_thread(attachments.load_image, str(current_user["_id"]), session_id, image_id)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    return Response(content=found[1], media_type=found[0], headers={"X-Content-Type-Options": "nosniff"})


class ChangeModelRequest(BaseModel):
    model: str = Field(min_length=1, max_length=300)


@router.patch("/api/code/sessions/{session_id}")
async def change_session_model(session_id: str, body: ChangeModelRequest,
                               current_user: dict = Depends(get_current_user)):
    """Use another model from the next message on."""
    _require_enabled()
    user_id = str(current_user["_id"])
    session = await load_session(session_id, user_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    model = await _allowed_model(user_id, body.model)
    session.model = model
    record = await get_store().get_session(session_id, user_id)
    if record:
        record.model = model
        await get_store().save_session(record)
    return {"model": model, "model_label": model_label(model, await usable_models(user_id))}


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)


@router.put("/api/code/sessions/{session_id}/title")
async def rename_session(session_id: str, body: RenameRequest, current_user: dict = Depends(get_current_user)):
    _require_enabled()
    user_id = str(current_user["_id"])
    title = title_from(body.title)
    if not title:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Type a name.")
    if await get_store().get_session(session_id, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    await get_store().set_title(session_id, user_id, title)
    return {"title": title}


@router.delete("/api/code/sessions/{session_id}")
async def delete_session(session_id: str, current_user: dict = Depends(get_current_user)):
    """Remove a session and its messages for good."""
    _require_enabled()
    user_id = str(current_user["_id"])
    if await get_store().get_session(session_id, user_id) is None and hub.get(session_id, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    if hub.turn_locked(session_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stop the agent first, then remove the session.")
    await get_store().delete_session(session_id, user_id)
    hub.remove(session_id)
    return {"removed": session_id}


@router.get("/api/code/sessions/{session_id}")
async def get_session(session_id: str, current_user: dict = Depends(get_current_user)):
    _require_enabled()
    session = await load_session(session_id, str(current_user["_id"]))
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    user_id = str(current_user["_id"])
    model = as_model_id(session.model) or await default_model(user_id)
    return {
        "session_id": session.id,
        "workspace": session.workspace,
        "mode": session.mode,
        "created": session.created.isoformat(),
        "driver_connected": hub.has_role(session.id, "driver"),
        "model": model,
        "model_label": model_label(model, await usable_models(user_id)),
        "connectors": await _session_connectors(session.id, user_id),
    }


async def _session_connectors(session_id: str, user_id: str) -> list[str]:
    record = await get_store().get_session(session_id, user_id)
    return list(record.connectors) if record else []


async def _available_connectors(user_id: str) -> list:
    try:
        return await connectors_mod.available(user_id)
    except CapabilityCatalogError:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Connectors couldn't be read just now.") from None


@router.get("/api/code/connectors")
async def list_connectors(current_user: dict = Depends(get_current_user)):
    """The person's Nova connectors as the coding agent can use them: names and counts only."""
    _require_enabled()
    found = await _available_connectors(str(current_user["_id"])) if settings.ENABLE_GOVERNED_TOOL_RUNTIME else []
    return {"enabled": settings.ENABLE_GOVERNED_TOOL_RUNTIME, "limit": settings.MCP_MAX_ACTIVE_TOOLS_PER_AGENT,
            "connectors": [{"id": c.id, "name": c.name, "icon": c.icon, "tools": len(c.tools), "problem": c.problem}
                           for c in found]}


class ConnectorChoice(BaseModel):
    connectors: list[str] = Field(max_length=50)


@router.put("/api/code/sessions/{session_id}/connectors")
async def set_session_connectors(session_id: str, body: ConnectorChoice,
                                 current_user: dict = Depends(get_current_user)):
    """Which connectors this session's agent may use, from the next message on."""
    _require_enabled()
    user_id = str(current_user["_id"])
    if await get_store().get_session(session_id, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    if hub.turn_locked(session_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Wait for the agent to finish, or stop it.")
    chosen = list(dict.fromkeys(body.connectors))
    if chosen:
        if not settings.ENABLE_GOVERNED_TOOL_RUNTIME:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="Connectors aren't enabled on this server.")
        known = {c.id: len(c.tools) for c in await _available_connectors(user_id)}
        if any(c not in known for c in chosen):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="That connector isn't yours.")
        total, limit = sum(known[c] for c in chosen), settings.MCP_MAX_ACTIVE_TOOLS_PER_AGENT
        if total > limit:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"These connectors have {total} tools; a session can use {limit}. "
                                       "Switch one off first.")
    await get_store().set_connectors(session_id, user_id, chosen)
    return {"connectors": chosen}


class SkillBody(BaseModel):
    name: str = Field(max_length=64)
    description: str = Field(max_length=2000)
    instructions: str = Field(max_length=40_000)
    enabled: bool = True


def _skill_values(body: SkillBody) -> dict:
    values = {"name": body.name.strip(), "description": body.description.strip(),
              "instructions": body.instructions.strip(), "enabled": body.enabled}
    problem = problem_with(values["name"], values["description"], values["instructions"])
    if problem:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=problem)
    return values


async def _my_skills(user_id: str) -> list[dict]:
    try:
        return await get_skill_store().list(user_id)
    except Exception:  # noqa: BLE001 - say so rather than show an empty list
        logger.exception("Nova Code couldn't read skills")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Skills couldn't be read just now.") from None


async def _save_skill(user_id: str, skill_id: str, values: dict, others: list[dict]) -> dict:
    if any(r["name"] == values["name"] for r in others):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You already have a skill with that name.")
    await get_skill_store().save(user_id, skill_id, values)
    return {"id": skill_id, **values}


@router.get("/api/code/skills")
async def list_skills(current_user: dict = Depends(get_current_user)):
    _require_enabled()
    records = await _my_skills(str(current_user["_id"]))
    return {"skills": [{key: r[key] for key in ("id", "name", "description", "instructions", "enabled")}
                       for r in records],
            "library": [{"name": s.name, "description": s.description, "group": s.group} for s in library()]}


@router.post("/api/code/skills", status_code=status.HTTP_201_CREATED)
async def create_skill(body: SkillBody, current_user: dict = Depends(get_current_user)):
    _require_enabled()
    user_id = str(current_user["_id"])
    values, mine = _skill_values(body), await _my_skills(user_id)
    if len(mine) >= MAX_SKILLS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail=f"You can keep {MAX_SKILLS} skills. Delete one first.")
    return await _save_skill(user_id, "sk_" + secrets.token_hex(12), values, mine)


@router.put("/api/code/skills/{skill_id}")
async def update_skill(skill_id: str, body: SkillBody, current_user: dict = Depends(get_current_user)):
    _require_enabled()
    user_id = str(current_user["_id"])
    values, mine = _skill_values(body), await _my_skills(user_id)
    if not any(r["id"] == skill_id for r in mine):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Skill not found")
    return await _save_skill(user_id, skill_id, values, [r for r in mine if r["id"] != skill_id])


@router.delete("/api/code/skills/{skill_id}")
async def delete_skill(skill_id: str, current_user: dict = Depends(get_current_user)):
    _require_enabled()
    user_id = str(current_user["_id"])
    if not any(r["id"] == skill_id for r in await _my_skills(user_id)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Skill not found")
    await get_skill_store().delete(user_id, skill_id)
    return {"removed": skill_id}


class AttachRequest(BaseModel):
    from_session: str = Field(min_length=1, max_length=100)


@router.post("/api/code/sessions/{session_id}/attach")
async def attach_session(session_id: str, body: AttachRequest, request: Request,
                         current_user: dict = Depends(get_current_user)):
    """Use the folder already connected to another session: its driver is asked to serve this one too."""
    _require_enabled()
    user_id = str(current_user["_id"])
    target = await load_session(session_id, user_id)
    source = await load_session(body.from_session, user_id)
    if target is None or source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    if not hub.has_role(source.id, "driver"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That folder is no longer connected.")
    if not hub.has_role(target.id, "driver"):
        env = Envelope(v=PROTOCOL_VERSION, type=MessageType.DRIVER_ATTACH, session_id=source.id,
                       payload={"session_id": target.id, "token": issue_driver_token(target.id, user_id)})
        hub.publish(source.id, env, to="driver", buffer=False)  # never replayed: it carries a token
    return {"attached": True}


class SideMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=20_000)


class SideRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4_000)
    history: list[SideMessage] = Field(default_factory=list, max_length=10)


@router.post("/api/code/sessions/{session_id}/side")
async def side_question(session_id: str, body: SideRequest, current_user: dict = Depends(get_current_user)):
    """A read-only side chat about the session."""
    _require_enabled()
    session = await load_session(session_id, str(current_user["_id"]))
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    try:
        return await get_runtime().side_chat(session, body.question, [m.model_dump() for m in body.history])
    except SideRefused as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from None
    except ModelUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except (ModelCallError, ToolCallingUnavailable) as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from None
    except RuntimeError:
        logger.exception("Nova Code side chat failed for %s", session_id)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The model call failed. Try again.") from None


@router.post("/api/code/sessions/{session_id}/driver-token")
async def create_driver_token(session_id: str, request: Request, current_user: dict = Depends(get_current_user)):
    """A 12-hour token that lets the dev driver join this session, plus the command to run it."""
    _require_enabled()
    user_id = str(current_user["_id"])
    if await load_session(session_id, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    token = issue_driver_token(session_id, user_id)
    server = str(request.base_url).rstrip("/")
    command = (f"python -m nova.code.driver --server {server} --session {session_id} "
               f'--token {token} --folder "<your project folder>"')
    return {"token": token, "expires_in": int(DRIVER_TOKEN_TTL.total_seconds()), "command": command}


def _publish_driver_state(session_id: str) -> None:
    env = Envelope(v=PROTOCOL_VERSION, type=MessageType.SESSION_STATE, session_id=session_id,
                   payload={"driver_connected": hub.has_role(session_id, "driver")})
    hub.publish(session_id, env, to="ui")


async def _authenticate(websocket: WebSocket, session_id: str, role: str) -> str | None:
    """The owner's user id, or None after closing the socket with 1008."""
    driver_token = websocket.query_params.get("driver_token")
    if role == "driver" and driver_token is not None:
        await websocket.accept()
        user_id = verify_driver_token(driver_token, session_id) if origin_allowed(websocket) else None
        if user_id is None:
            await websocket.close(code=POLICY_VIOLATION)
        return user_id
    user = await authenticate_websocket(websocket, accept_first=True)
    return str(user["_id"]) if user is not None else None


def _error(session_id: str, code: str, message: str) -> dict:
    env = Envelope(v=PROTOCOL_VERSION, type=MessageType.ERROR, session_id=session_id,
                   payload={"code": code, "message": message})
    return env.model_dump(mode="json")


async def _receive_frame(websocket: WebSocket) -> str | bytes | None:
    """Next text or binary frame, or None when the client has gone."""
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        return None
    if message.get("text") is not None:
        return message["text"]
    return message.get("bytes") or b""


async def _refuse_unavailable(websocket: WebSocket, session_id: str) -> None:
    """Tell the client why (an error frame), then close with 1013 so it tries again later."""
    with suppress(Exception):
        await websocket.send_json(_error(session_id, "live_unavailable", LIVE_UNAVAILABLE))
    with suppress(Exception):
        await websocket.close(code=TRY_AGAIN_LATER)


@router.websocket("/api/code/ws/{session_id}")
async def session_socket(websocket: WebSocket, session_id: str):
    # Every refusal below is accept-then-close(1008) so the browser sees 1008
    # and stops retrying (see authenticate_websocket).
    role = websocket.query_params.get("role")
    if not settings.NOVA_CODE_ENABLED or role not in ROLE_SENDS or len(session_id) > 100:
        await websocket.accept()
        await websocket.close(code=POLICY_VIOLATION)
        return
    user_id = await _authenticate(websocket, session_id, role)
    if user_id is None:
        return
    if not _live():
        await _refuse_unavailable(websocket, session_id)
        return
    session = await load_session(session_id, user_id)
    if session is None:
        await websocket.close(code=POLICY_VIOLATION)
        return
    runtime = get_runtime()
    if role == "driver" and hub.has_role(session_id, "driver"):
        await websocket.close(code=DRIVER_ALREADY_CONNECTED)
        return

    # The first frame must be hello, so the server knows what to replay.
    try:
        raw = await asyncio.wait_for(_receive_frame(websocket), HELLO_TIMEOUT_SECONDS)
        hello = parse_frame(raw) if raw is not None else None
    except (asyncio.TimeoutError, ProtocolError, WebSocketDisconnect):
        hello = None
    if hello is None or hello.type != MessageType.HELLO or hello.session_id != session_id:
        with suppress(RuntimeError, WebSocketDisconnect):
            await websocket.close(code=POLICY_VIOLATION)
        return
    last_seq = hello.payload.get("last_seq", 0)
    if not isinstance(last_seq, int) or isinstance(last_seq, bool) or last_seq < 0:
        last_seq = 0
    folder = hello.payload.get("folder")
    if role == "driver" and isinstance(folder, str) and 0 < len(folder) <= 64:
        try:
            await get_store().set_folder(session_id, user_id, folder)
        except Exception:  # noqa: BLE001 - only the one-agent-per-folder check depends on it
            logger.exception("Nova Code couldn't record the folder of %s", session_id)
    epoch = hello.payload.get("epoch")
    if (epoch is not None and epoch != hub.epoch(session_id)) or last_seq > hub.current_seq(session_id):
        # The replay was rebuilt since this client last saw it (restart, rewind): its seq numbers mean
        # nothing now. A page takes everything again; a driver starts fresh (below).
        last_seq = 0

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)
    overflowed = asyncio.Event()

    def enqueue(env: Envelope) -> None:
        # Never drop silently: a gap would be skipped for good once the client
        # sees a later seq. Close instead, and let the replay fill it.
        if overflowed.is_set():
            return
        if queue.full():
            overflowed.set()
            return
        queue.put_nowait(env)

    def on_event(env: Envelope) -> None:
        # Publishers may run on worker threads; only touch the queue on its loop.
        loop.call_soon_threadsafe(enqueue, env)

    if role == "driver" and last_seq == 0:
        # A driver that is starting fresh must never re-run old tool requests
        # (edits, commands). Only a driver that reconnects gets what it missed.
        last_seq = hub.current_seq(session_id)
    # Subscribe before reading the replay buffer so nothing falls between them.
    try:
        unsubscribe = hub.subscribe(session_id, role, on_event, exclusive=(role == "driver"))
    except RoleTaken:
        await websocket.close(code=DRIVER_ALREADY_CONNECTED)
        return
    tasks: list[asyncio.Task] = []
    if role == "driver":
        _publish_driver_state(session_id)
    try:
        replayed, truncated = hub.replay(session_id, last_seq, role)
        welcome = Envelope(v=PROTOCOL_VERSION, type=MessageType.WELCOME, session_id=session_id,
                           payload={"protocol": PROTOCOL_VERSION, "role": role, "replay_truncated": truncated,
                                    "epoch": hub.epoch(session_id),
                                    "state": {"driver_connected": hub.has_role(session_id, "driver"),
                                              "running": runtime.is_running(session_id)}})
        await websocket.send_json(welcome.model_dump(mode="json"))
        sent_up_to = last_seq
        shown_running = [bool(welcome.payload["state"]["running"])]
        for env in replayed:
            await websocket.send_json(env.model_dump(mode="json"))
            sent_up_to = env.seq

        async def send_events() -> None:
            nonlocal sent_up_to
            while True:
                if overflowed.is_set() and queue.empty():
                    await websocket.close(code=TRY_AGAIN_LATER)
                    return
                getter = asyncio.ensure_future(queue.get())
                waiter = asyncio.ensure_future(overflowed.wait())
                done, pending = await asyncio.wait({getter, waiter}, return_when=asyncio.FIRST_COMPLETED)
                for task in pending:
                    task.cancel()
                if getter not in done:
                    continue
                env = getter.result()
                if env.seq is not None and env.seq <= sent_up_to:
                    continue  # already delivered by the replay
                sent_up_to = env.seq if env.seq is not None else sent_up_to
                if env.type == MessageType.SESSION_STATE and "running" in env.payload:
                    shown_running[0] = bool(env.payload["running"])
                await websocket.send_json(env.model_dump(mode="json"))

        async def watch_shared_state() -> None:
            # A copy that dies mid-turn never sends running:false; whoever notices first tells the page.
            # If Redis lost the session (restarted without its data), nothing reaches this socket any more:
            # have the client reconnect, which restores the session from the store.
            while True:
                await asyncio.sleep(LOST_TURN_CHECK_SECONDS)
                try:
                    if not hub.epoch(session_id):
                        await websocket.close(code=SERVICE_RESTART)
                        return
                    if role == "ui":
                        runtime.check_lost_turn(session_id, last_running=shown_running[0])
                except redis.RedisError:
                    await _refuse_unavailable(websocket, session_id)
                    return

        async def receive_frames() -> None:
            allowed = ROLE_SENDS[role]
            while True:
                raw = await _receive_frame(websocket)
                if raw is None:
                    return
                try:
                    env = parse_frame(raw)
                except ProtocolError as err:
                    await websocket.send_json(_error(session_id, err.code, err.message))
                    continue
                if env.session_id != session_id:
                    await websocket.send_json(_error(session_id, "session_mismatch", "This socket belongs to another session."))
                    continue
                if env.type == MessageType.PING:
                    pong = Envelope(v=PROTOCOL_VERSION, type=MessageType.PONG, session_id=session_id)
                    await websocket.send_json(pong.model_dump(mode="json"))
                    continue
                target = allowed.get(env.type)
                if target is None:
                    await websocket.send_json(_error(session_id, "type_not_allowed", f"A {role} may not send {env.type.value}."))
                    continue
                if role == "ui" and env.type in (MessageType.TOOL_REQUEST, MessageType.TOOL_CANCEL):
                    problem = _page_request_problem(env)
                    if problem:
                        await websocket.send_json(_error(session_id, "bad_request", problem))
                        continue
                    if env.type == MessageType.TOOL_REQUEST:
                        _remember_page_call(session_id, env.payload["call_id"], env.payload["op"])
                try:
                    stored = hub.publish(session_id, env, to=target, buffer=_keep_for_replay(session_id, env, role),
                                         origin=role)
                except redis.RedisError:  # say so instead of dropping the frame: the page shows it and retries
                    logger.warning("Nova Code lost Redis while handling a frame for %s", session_id)
                    await _refuse_unavailable(websocket, session_id)
                    return
                runtime.on_event(session, stored, role)

        tasks = [asyncio.create_task(send_events()), asyncio.create_task(receive_frames())]
        if hub.shared:
            tasks.append(asyncio.create_task(watch_shared_state()))
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except WebSocketDisconnect:
        pass
    finally:
        unsubscribe()
        if role == "driver" and hub.get(session_id, user_id) is not None:
            _publish_driver_state(session_id)
            if not hub.has_role(session_id, "driver"):
                runtime.driver_left(session_id)
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError, WebSocketDisconnect):
                await task
