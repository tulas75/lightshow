"""In-memory live show control: which show is armed, when it starts and whether it runs.

A plain class with no HTTP knowledge. Every time it needs comes from the module attribute
``clock.server_now_ms`` (called through the module, never a bound import), so tests can pin the
clock; the state itself is derived from the stored ``t0`` and the timeline duration, never kept as
a separate field that could drift.
"""

from typing import Any, Literal

from lightshow.live import clock
from lightshow.shows import Timeline

LiveState = Literal["idle", "armed", "starting", "running"]


class LiveShow:
    """The one live show of this process: armed timeline, its ``t0`` and the derived state.

    ``show_id``, ``timeline`` and ``t0_ms`` are all ``None`` while idle. The show name is never
    stored separately: it lives on the timeline.
    """

    def __init__(self) -> None:
        self.show_id: int | None = None
        self.timeline: Timeline | None = None
        self.t0_ms: int | None = None

    def state_at(self, now_ms: int) -> LiveState:
        """The state at ``now_ms``: pure, so a call with an explicit time never reads the clock."""
        if self.show_id is None or self.timeline is None:
            return "idle"
        if self.t0_ms is None:
            return "armed"
        if now_ms >= self.t0_ms + self.timeline.duration_ms:
            # Finished: the show stays armed and keeps its t0, so it can simply be started again.
            return "armed"
        if now_ms < self.t0_ms:
            return "starting"
        return "running"

    @property
    def state(self) -> LiveState:
        """The state right now, from the server clock; idle never reads the clock."""
        if self.show_id is None or self.timeline is None:
            return "idle"
        return self.state_at(clock.server_now_ms())

    def snapshot(self) -> dict[str, Any]:
        """The state message sent to fans: everything a phone needs to schedule the show."""
        timeline = self.timeline
        return {
            "type": "state",
            "state": self.state,
            "show_name": (timeline.show_name or None) if timeline else None,
            "timeline": timeline.model_dump(mode="json") if timeline else None,
            "t0": self.t0_ms,
        }

    def arm(self, show_id: int, timeline: Timeline) -> None:
        """Arm ``timeline`` as the show to run; any previous ``t0`` is dropped."""
        self.show_id = show_id
        self.timeline = timeline
        self.t0_ms = None

    def start(self, t0_ms: int) -> None:
        """Schedule the armed show to start at ``t0_ms`` on the server clock."""
        self.t0_ms = t0_ms

    def stop(self) -> None:
        """Abort the running or scheduled show, keeping the show armed for another start."""
        self.t0_ms = None

    def disarm(self) -> None:
        """Forget the armed show entirely."""
        self.show_id = None
        self.timeline = None
        self.t0_ms = None
