"""Shared sign-in for WebSocket routes: origin allow-list plus the normal JWT checks."""

from bson.errors import InvalidId
from fastapi import HTTPException, WebSocket
from fastapi.security import HTTPAuthorizationCredentials

from nova.auth.dependencies import get_current_user
from nova.auth.ws_tickets import redeem_ticket
from nova.settings import settings

POLICY_VIOLATION = 1008


def origin_allowed(websocket: WebSocket) -> bool:
    """No Origin (a non-browser client) or one on the CORS allow-list."""
    origin = websocket.headers.get("origin")
    return not origin or "*" in settings.CORS_ORIGINS or origin in settings.CORS_ORIGINS


async def authenticate_websocket(websocket: WebSocket, *, accept_first: bool = False) -> dict | None:
    """Return the signed-in user, or close the socket with 1008 and return None.

    Native browser WebSockets cannot set an Authorization header, so they bring a
    one-use `ticket` from POST /api/auth/ws-ticket instead. The access token itself
    is never accepted in the address, because addresses are written to logs.

    With accept_first the handshake is accepted before the checks, so a refusal
    reaches the browser as close code 1008. A close before accept arrives as an
    HTTP 403 handshake failure (close code 1006), which clients treat as a drop.
    """
    if accept_first:
        await websocket.accept()
    if not origin_allowed(websocket):
        await websocket.close(code=POLICY_VIOLATION)
        return None

    authorization = websocket.headers.get("authorization", "")
    scheme, _, header_token = authorization.partition(" ")
    token = header_token if scheme.lower() == "bearer" else ""
    ticket = websocket.query_params.get("ticket")
    if not token and ticket:
        token = await redeem_ticket(ticket)
    if not token:
        await websocket.close(code=POLICY_VIOLATION)
        return None
    try:
        return await get_current_user(websocket, HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))
    except (HTTPException, ValueError, InvalidId):
        await websocket.close(code=POLICY_VIOLATION)
        return None
