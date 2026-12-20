"""Fan routes: the clock-sync WebSocket and the public live state.

A fan sends ``{"type": "ping", "t0": <its clock in ms>}``; the server answers with
``{"type": "pong", "t0": ..., "t1": ..., "t2": ...}``, its receive and send times in milliseconds.
Bad input gets an error reply; it never closes the socket. On connect the server first sends the
current live state, so a late joiner catches up.
"""

import json
from typing import Any

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect

from lightshow.live import FanHub, LiveShow, clock

router = APIRouter(tags=["fan"])


@router.get("/api/live/state")
def live_state(request: Request) -> dict[str, Any]:
    """The current live show state, so a fan can catch up without a WebSocket."""
    live: LiveShow = request.app.state.live
    return live.snapshot()


def _reply(text: str, received_at: int) -> dict[str, Any]:
    """The reply to one fan message; never raises, invalid input becomes an error message."""
    try:
        message = json.loads(text)
    except json.JSONDecodeError:
        return {"type": "error", "detail": "invalid json"}
    if not isinstance(message, dict):
        return {"type": "error", "detail": "expected a JSON object"}
    if message.get("type") != "ping":
        return {"type": "error", "detail": "unknown message type"}
    t0 = message.get("t0")
    if isinstance(t0, bool) or not isinstance(t0, (int, float)):
        return {"type": "error", "detail": "ping needs a numeric t0"}
    return {
        "type": "pong",
        "t0": t0,
        "t1": received_at,
        # Last thing before returning, so t2 is the server time just before sending.
        "t2": clock.server_now_ms(),
    }


@router.websocket("/ws/fan")
async def fan_socket(websocket: WebSocket) -> None:
    """Accept a fan, send it the current state, answer pings and stay in the hub until it leaves."""
    hub: FanHub = websocket.app.state.fan_hub
    live: LiveShow = websocket.app.state.live
    await websocket.accept()
    hub.register(websocket)
    try:
        # First frame after registering, so a fan opening mid-show catches up immediately.
        await websocket.send_text(json.dumps(live.snapshot()))
        while True:
            text = await websocket.receive_text()
            t1 = clock.server_now_ms()
            reply = _reply(text, t1)
            await websocket.send_text(json.dumps(reply))
    except WebSocketDisconnect:
        pass
    finally:
        hub.unregister(websocket)
