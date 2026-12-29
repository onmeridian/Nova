"""Versioned message envelope shared by the Nova Code UI, Code Gateway and drivers.

Every frame on /api/code/ws/{session_id} is one JSON envelope. The frontend
copy lives in Arena-Frontend src/features/code/protocol/envelope.js and the
published JSON schema in docs/nova-code/protocol.schema.json.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

PROTOCOL_VERSION = 1
# The backend accepts the current and the previous protocol version.
SUPPORTED_VERSIONS: frozenset[int] = frozenset({1})
MAX_FRAME_BYTES = 1_048_576


class MessageType(str, Enum):
    HELLO = "hello"
    WELCOME = "welcome"
    USER_MESSAGE = "user.message"
    AGENT_DELTA = "agent.delta"
    AGENT_STEP = "agent.step"
    AGENT_TODO = "agent.todo"
    SESSION_COMPACTED = "session.compacted"
    TOOL_REQUEST = "tool.request"
    TOOL_OUTPUT = "tool.output"
    TOOL_RESULT = "tool.result"
    TOOL_CANCEL = "tool.cancel"
    DRIVER_ATTACH = "driver.attach"  # server to driver: serve another session too
    APPROVAL_REQUEST = "approval.request"
    APPROVAL_DECISION = "approval.decision"
    RUN_CANCEL = "run.cancel"
    RUN_DONE = "run.done"
    FS_EVENT = "fs.event"
    SESSION_STATE = "session.state"
    PING = "ping"
    PONG = "pong"
    ERROR = "error"
    TURN_STORED = "turn.stored"
    CODE_REWIND_PLAN = "code.rewind.plan"
    CODE_REWIND_PLAN_RESULT = "code.rewind.plan.result"
    CODE_REWIND = "code.rewind"
    CODE_REWOUND = "code.rewound"
    CODE_COMMIT_SUGGEST = "code.commit.suggest"
    CODE_COMMIT_SUGGESTION = "code.commit.suggestion"
    USAGE = "usage"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    v: int
    type: MessageType
    session_id: str = Field(min_length=1, max_length=100)
    turn_id: Optional[str] = Field(default=None, max_length=100)
    # Assigned by the server when it stores the event; clients send null.
    seq: Optional[int] = Field(default=None, ge=0)
    id: str = Field(default_factory=lambda: uuid4().hex, min_length=1, max_length=100)
    ts: datetime = Field(default_factory=_now)
    payload: dict[str, Any] = Field(default_factory=dict)


class ProtocolError(Exception):
    """A frame that cannot be accepted. `code` is sent back in an error envelope."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def parse_frame(raw: str | bytes) -> Envelope:
    size = len(raw) if isinstance(raw, bytes) else len(raw.encode("utf-8"))
    if size > MAX_FRAME_BYTES:
        raise ProtocolError("frame_too_large", f"Frames are limited to {MAX_FRAME_BYTES} bytes.")
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise ProtocolError("bad_json", "The frame is not valid JSON.") from None
    if not isinstance(data, dict):
        raise ProtocolError("bad_envelope", "The frame must be a JSON object.")
    version = data.get("v")
    if isinstance(version, int) and not isinstance(version, bool) and version not in SUPPORTED_VERSIONS:
        raise ProtocolError("unsupported_version", f"Protocol version {version} is not supported.")
    try:
        return Envelope.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first.get("loc", ())) or "frame"
        raise ProtocolError("bad_envelope", f"Invalid envelope field: {where}.") from None


def envelope_json_schema() -> dict[str, Any]:
    return Envelope.model_json_schema()
