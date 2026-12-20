"""Admin live routes: the connected-fan count and arming, starting, stopping, disarming a show.

Every route requires the admin session cookie. The state-changing routes broadcast the new state
to every connected fan, so a phone that is already open follows along without polling.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from lightshow.auth import require_admin
from lightshow.db import SessionDep
from lightshow.live import FanHub, LiveShow, clock
from lightshow.shows import ShowRecord, compile_show, show_of

router = APIRouter(prefix="/api/admin/live", tags=["admin"])

AdminDep = Annotated[str, Depends(require_admin)]


class ArmRequest(BaseModel):
    """Which stored show to arm for the next start."""

    show_id: int


class StartRequest(BaseModel):
    """How far ahead of the server clock the show should start."""

    lead_ms: int = Field(default=3000, ge=1000, le=10_000)


def _busy() -> HTTPException:
    return HTTPException(status_code=409, detail="show is starting or running")


@router.get("/fans")
def connected_fans(request: Request, _admin: AdminDep) -> dict[str, int]:
    """How many fans are connected right now."""
    hub: FanHub = request.app.state.fan_hub
    return {"connected": hub.count}


@router.post("/arm")
async def arm_show(
    body: ArmRequest, request: Request, session: SessionDep, _admin: AdminDep
) -> dict[str, Any]:
    """Arm a stored show, replacing whatever was armed; refused while a show is under way."""
    live: LiveShow = request.app.state.live
    hub: FanHub = request.app.state.fan_hub
    if live.state in ("starting", "running"):
        raise _busy()
    record = session.get(ShowRecord, body.show_id)
    if record is None:
        raise HTTPException(status_code=404, detail="show not found")
    assert record.id is not None  # every stored row has an id
    try:
        timeline = compile_show(show_of(record))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    live.arm(record.id, timeline)
    snap = live.snapshot()
    await hub.broadcast(snap)
    return snap


@router.post("/start")
async def start_show(
    request: Request, _admin: AdminDep, body: StartRequest | None = None
) -> dict[str, int]:
    """Schedule the armed show to start ``lead_ms`` from now; the clock is read once."""
    live: LiveShow = request.app.state.live
    hub: FanHub = request.app.state.fan_hub
    lead_ms = body.lead_ms if body is not None else StartRequest().lead_ms
    now = clock.server_now_ms()
    if live.state_at(now) != "armed":
        raise HTTPException(status_code=409, detail="no show armed")
    t0 = now + lead_ms
    live.start(t0)
    await hub.broadcast(live.snapshot())
    return {"t0": t0, "server_now": now}


@router.post("/stop")
async def stop_show(request: Request, _admin: AdminDep) -> dict[str, Any]:
    """Abort the show: fans get an immediate stop and then the new state; never refused."""
    live: LiveShow = request.app.state.live
    hub: FanHub = request.app.state.fan_hub
    live.stop()
    await hub.broadcast({"type": "stop"})
    snap = live.snapshot()
    await hub.broadcast(snap)
    return snap


@router.post("/disarm")
async def disarm_show(request: Request, _admin: AdminDep) -> dict[str, Any]:
    """Drop the armed show; refused while a show is starting or running."""
    live: LiveShow = request.app.state.live
    hub: FanHub = request.app.state.fan_hub
    if live.state in ("starting", "running"):
        raise _busy()
    live.disarm()
    snap = live.snapshot()
    await hub.broadcast(snap)
    return snap
