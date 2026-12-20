"""The in-memory registry of connected fan sockets and the broadcast to all of them."""

import json
from typing import Any, Protocol


class FanSocket(Protocol):
    """The only thing the hub needs from a socket: sending one text frame.

    ``starlette.websockets.WebSocket`` satisfies this structurally.
    """

    async def send_text(self, data: str) -> None: ...


class FanHub:
    """Every connected fan socket, held in memory while the process runs."""

    def __init__(self) -> None:
        self._sockets: set[FanSocket] = set()

    @property
    def count(self) -> int:
        """How many fans are connected right now."""
        return len(self._sockets)

    def register(self, socket: FanSocket) -> None:
        """Add a connected fan socket."""
        self._sockets.add(socket)

    def unregister(self, socket: FanSocket) -> None:
        """Forget a fan socket; unregistering twice is safe."""
        self._sockets.discard(socket)

    async def broadcast(self, message: dict[str, Any]) -> None:
        """Send ``message`` as JSON to every connected fan.

        A socket that fails to send is dropped, and the other sockets still get the message: one
        dead phone must never stop a broadcast.
        """
        payload = json.dumps(message)
        for socket in list(self._sockets):
            try:
                await socket.send_text(payload)
            except Exception:
                self._sockets.discard(socket)
