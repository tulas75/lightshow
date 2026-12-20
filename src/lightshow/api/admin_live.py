"""Admin live routes: how many fans are connected to the live WebSocket.

Every route requires the admin session cookie.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from lightshow.auth import require_admin
from lightshow.live import FanHub

router = APIRouter(prefix="/api/admin/live", tags=["admin"])

AdminDep = Annotated[str, Depends(require_admin)]


@router.get("/fans")
def connected_fans(request: Request, _admin: AdminDep) -> dict[str, int]:
    """How many fans are connected right now."""
    hub: FanHub = request.app.state.fan_hub
    return {"connected": hub.count}
