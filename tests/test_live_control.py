"""Tests for live show control: idle/armed/starting/running, the admin routes and the broadcast."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lightshow.app import create_app
from lightshow.auth import SESSION_COOKIE_NAME, create_session_token, hash_password
from lightshow.config import Settings
from lightshow.live import LiveShow, clock
from lightshow.shows import Show, Timeline, compile_show

PASSWORD = "correct horse battery staple"
SECRET = "x" * 32

BPM = 120
BEATS_PER_BAR = 4
BARS = 2
# bpm 120 in 4/4 is a 2000 ms bar, so the two bars of the only block last 4000 ms.
DURATION_MS = round(BARS * (60_000 / BPM) * BEATS_PER_BAR)

SHOW: dict[str, Any] = {
    "name": "demo",
    "bpm": BPM,
    "beats_per_bar": BEATS_PER_BAR,
    "blocks": [{"start_bar": 1, "bars": BARS, "effect": {"type": "on"}}],
}

IDLE_SNAPSHOT: dict[str, Any] = {
    "type": "state",
    "state": "idle",
    "show_name": None,
    "timeline": None,
    "t0": None,
}


@pytest.fixture(scope="module")
def password_hash() -> str:
    return hash_password(PASSWORD)


def make_settings(password_hash: str) -> Settings:
    values: dict[str, object] = {
        "database_url": "sqlite://",
        "admin_password_hash": password_hash,
        "secret_key": SECRET,
    }
    return Settings(**values)  # pyright: ignore[reportArgumentType]


@pytest.fixture
def client(password_hash: str) -> Iterator[TestClient]:
    settings = make_settings(password_hash)
    with TestClient(create_app(settings)) as client:
        client.cookies.set(SESSION_COOKIE_NAME, create_session_token(settings, "admin"))
        yield client


@pytest.fixture
def anonymous_client(password_hash: str) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(password_hash))) as client:
        yield client


class MutableClock:
    """A server clock the test moves by setting ``now``."""

    def __init__(self, now: int = 1_000_000) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now


@pytest.fixture
def clk(monkeypatch: pytest.MonkeyPatch) -> MutableClock:
    """A mutable server clock, patched on the ``lightshow.live.clock`` module attribute."""
    clock_ = MutableClock()
    monkeypatch.setattr(clock, "server_now_ms", clock_)
    return clock_


@pytest.fixture
def show_id(client: TestClient) -> int:
    response = client.post("/api/admin/shows/", json=SHOW)
    assert response.status_code == 201
    return response.json()["id"]


def compiled_timeline() -> Timeline:
    return compile_show(Show.model_validate(SHOW))


def arm(client: TestClient, show_id: int) -> dict[str, Any]:
    response = client.post("/api/admin/live/arm", json={"show_id": show_id})
    assert response.status_code == 200
    snapshot: dict[str, Any] = response.json()
    return snapshot


def start(client: TestClient, lead_ms: int = 3000) -> Any:
    return client.post("/api/admin/live/start", json={"lead_ms": lead_ms})


def state_of(client: TestClient) -> dict[str, Any]:
    snapshot: dict[str, Any] = client.get("/api/live/state").json()
    return snapshot


# --- LiveShow on its own --------------------------------------------------------------


def test_state_at_walks_idle_armed_starting_running_and_finished() -> None:
    live = LiveShow()
    assert live.state_at(0) == "idle"

    live.arm(7, compiled_timeline())
    assert live.state_at(0) == "armed"

    live.start(100_000)
    assert live.state_at(99_999) == "starting"
    assert live.state_at(100_000) == "running"
    assert live.state_at(100_000 + DURATION_MS - 1) == "running"
    # Finished at exactly t0 + duration: still armed, t0 is kept.
    assert live.state_at(100_000 + DURATION_MS) == "armed"


def test_idle_never_reads_the_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> int:
        raise AssertionError("the clock must not be read while idle")

    monkeypatch.setattr(clock, "server_now_ms", boom)
    live = LiveShow()

    assert live.state == "idle"
    assert live.snapshot() == IDLE_SNAPSHOT


def test_snapshot_is_idle_when_nothing_is_armed(clk: MutableClock) -> None:
    assert LiveShow().snapshot() == IDLE_SNAPSHOT


def test_snapshot_carries_the_timeline_and_reports_t0_verbatim(clk: MutableClock) -> None:
    live = LiveShow()
    timeline = compiled_timeline()
    live.arm(3, timeline)
    assert live.snapshot() == {
        "type": "state",
        "state": "armed",
        "show_name": "demo",
        "timeline": timeline.model_dump(mode="json"),
        "t0": None,
    }

    live.start(50_000)
    clk.now = 50_000 + DURATION_MS + 1
    finished = live.snapshot()

    # The show finished but t0 stays set until stop() or arm().
    assert finished["state"] == "armed"
    assert finished["t0"] == 50_000


def test_mutators_clear_what_they_should() -> None:
    live = LiveShow()
    timeline = compiled_timeline()

    live.arm(1, timeline)
    assert (live.show_id, live.timeline, live.t0_ms) == (1, timeline, None)

    live.start(1_234)
    assert live.t0_ms == 1_234

    live.stop()
    assert (live.show_id, live.timeline, live.t0_ms) == (1, timeline, None)

    live.disarm()
    assert (live.show_id, live.timeline, live.t0_ms) == (None, None, None)


# --- Public state and auth ------------------------------------------------------------


def test_public_state_is_idle_without_admin(anonymous_client: TestClient) -> None:
    response = anonymous_client.get("/api/live/state")

    assert response.status_code == 200
    assert response.json() == IDLE_SNAPSHOT


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/admin/live/arm", {"show_id": 1}),
        ("/api/admin/live/start", {"lead_ms": 3000}),
        ("/api/admin/live/stop", None),
        ("/api/admin/live/disarm", None),
    ],
)
def test_live_routes_require_admin(
    anonymous_client: TestClient, path: str, body: dict[str, Any] | None
) -> None:
    response = anonymous_client.post(path, json=body)

    assert response.status_code == 401
    assert response.json() == {"detail": "not authenticated"}


# --- Arm ------------------------------------------------------------------------------


def test_arm_publishes_the_compiled_timeline(client: TestClient, show_id: int) -> None:
    snapshot = arm(client, show_id)

    assert snapshot["type"] == "state"
    assert snapshot["state"] == "armed"
    assert snapshot["show_name"] == "demo"
    assert snapshot["t0"] is None
    assert snapshot["timeline"]["show_name"] == "demo"
    assert snapshot["timeline"]["duration_ms"] == DURATION_MS
    assert snapshot["timeline"]["cues"] == [
        {"t_ms": 0, "on": True},
        {"t_ms": DURATION_MS, "on": False},
    ]
    assert state_of(client) == snapshot


def test_arm_unknown_show_is_404(client: TestClient, clk: MutableClock) -> None:
    response = client.post("/api/admin/live/arm", json={"show_id": 999})

    assert response.status_code == 404
    assert response.json() == {"detail": "show not found"}


def test_arm_replaces_the_armed_show(client: TestClient, show_id: int) -> None:
    arm(client, show_id)
    second = client.post("/api/admin/shows/", json={**SHOW, "name": "other"})
    assert second.status_code == 201
    other_id = second.json()["id"]

    snapshot = arm(client, other_id)

    assert snapshot["show_name"] == "other"


def test_arm_is_refused_while_starting_or_running(
    client: TestClient, clk: MutableClock, show_id: int
) -> None:
    arm(client, show_id)
    clk.now = 2_000
    assert start(client).status_code == 200

    while_starting = client.post("/api/admin/live/arm", json={"show_id": show_id})
    assert while_starting.status_code == 409
    assert while_starting.json() == {"detail": "show is starting or running"}

    clk.now = 5_000
    assert state_of(client)["state"] == "running"
    while_running = client.post("/api/admin/live/arm", json={"show_id": show_id})
    assert while_running.status_code == 409
    assert while_running.json() == {"detail": "show is starting or running"}


# --- Start ----------------------------------------------------------------------------


def test_start_without_an_armed_show_is_409(client: TestClient, clk: MutableClock) -> None:
    response = start(client)

    assert response.status_code == 409
    assert response.json() == {"detail": "no show armed"}


def test_start_schedules_t0_from_one_clock_read(
    client: TestClient, clk: MutableClock, show_id: int
) -> None:
    arm(client, show_id)
    clk.now = 5_000_000

    response = start(client, lead_ms=3000)

    assert response.status_code == 200
    assert response.json() == {"t0": 5_003_000, "server_now": 5_000_000}
    snapshot = state_of(client)
    assert snapshot["state"] == "starting"
    assert snapshot["t0"] == 5_003_000

    clk.now = 5_003_000
    assert state_of(client)["state"] == "running"

    clk.now = 5_003_000 + DURATION_MS
    finished = state_of(client)
    assert finished["state"] == "armed"
    assert finished["t0"] == 5_003_000


@pytest.mark.parametrize("body", [{}, None])
def test_start_leads_3000_ms_by_default(
    client: TestClient, clk: MutableClock, show_id: int, body: dict[str, Any] | None
) -> None:
    arm(client, show_id)
    clk.now = 1_000

    response = client.post("/api/admin/live/start", json=body)

    assert response.status_code == 200
    assert response.json() == {"t0": 4_000, "server_now": 1_000}


@pytest.mark.parametrize("lead_ms", [1000, 10_000])
def test_start_lead_bounds_are_inclusive(
    client: TestClient, clk: MutableClock, show_id: int, lead_ms: int
) -> None:
    arm(client, show_id)
    clk.now = 2_000

    response = start(client, lead_ms=lead_ms)

    assert response.status_code == 200
    assert response.json() == {"t0": 2_000 + lead_ms, "server_now": 2_000}


@pytest.mark.parametrize("lead_ms", [999, 10_001])
def test_start_lead_out_of_range_is_422(
    client: TestClient, clk: MutableClock, show_id: int, lead_ms: int
) -> None:
    arm(client, show_id)

    response = start(client, lead_ms=lead_ms)

    assert response.status_code == 422
    # The rejected request left the armed show untouched.
    assert state_of(client)["state"] == "armed"
    assert state_of(client)["t0"] is None


def test_start_while_starting_or_running_is_409(
    client: TestClient, clk: MutableClock, show_id: int
) -> None:
    arm(client, show_id)
    clk.now = 2_000
    assert start(client).status_code == 200

    while_starting = start(client)
    assert while_starting.status_code == 409
    assert while_starting.json() == {"detail": "no show armed"}

    clk.now = 5_000
    while_running = start(client)
    assert while_running.status_code == 409


def test_a_finished_show_can_be_started_again(
    client: TestClient, clk: MutableClock, show_id: int
) -> None:
    arm(client, show_id)
    clk.now = 2_000
    assert start(client).status_code == 200

    clk.now = 5_000 + DURATION_MS
    response = start(client, lead_ms=1000)

    assert response.status_code == 200
    assert response.json() == {
        "t0": 5_000 + DURATION_MS + 1000,
        "server_now": 5_000 + DURATION_MS,
    }


# --- Stop and disarm ------------------------------------------------------------------


def test_stop_is_never_refused(client: TestClient, clk: MutableClock, show_id: int) -> None:
    idle_stop = client.post("/api/admin/live/stop")
    assert idle_stop.status_code == 200
    assert idle_stop.json() == IDLE_SNAPSHOT

    arm(client, show_id)
    clk.now = 2_000
    assert start(client).status_code == 200
    clk.now = 5_000

    response = client.post("/api/admin/live/stop")

    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["state"] == "armed"
    assert snapshot["t0"] is None
    assert snapshot["show_name"] == "demo"
    assert state_of(client) == snapshot


def test_stop_keeps_the_show_armed_for_another_start(
    client: TestClient, clk: MutableClock, show_id: int
) -> None:
    arm(client, show_id)
    clk.now = 2_000
    assert start(client).status_code == 200
    client.post("/api/admin/live/stop")

    clk.now = 9_000
    response = start(client, lead_ms=2000)

    assert response.status_code == 200
    assert response.json() == {"t0": 11_000, "server_now": 9_000}


def test_disarm_drops_the_show(client: TestClient, clk: MutableClock, show_id: int) -> None:
    arm(client, show_id)

    response = client.post("/api/admin/live/disarm")

    assert response.status_code == 200
    assert response.json() == IDLE_SNAPSHOT
    assert state_of(client) == IDLE_SNAPSHOT


def test_disarm_while_idle_is_fine(client: TestClient, clk: MutableClock) -> None:
    response = client.post("/api/admin/live/disarm")

    assert response.status_code == 200
    assert response.json() == IDLE_SNAPSHOT


def test_disarm_is_refused_while_starting_or_running(
    client: TestClient, clk: MutableClock, show_id: int
) -> None:
    arm(client, show_id)
    clk.now = 2_000
    assert start(client).status_code == 200

    while_starting = client.post("/api/admin/live/disarm")
    assert while_starting.status_code == 409
    assert while_starting.json() == {"detail": "show is starting or running"}

    clk.now = 5_000
    while_running = client.post("/api/admin/live/disarm")
    assert while_running.status_code == 409
    assert state_of(client)["state"] == "running"


# --- Fans: snapshot on connect and broadcasts -----------------------------------------


def test_fan_gets_the_current_state_on_connect(
    client: TestClient, clk: MutableClock, show_id: int
) -> None:
    arm(client, show_id)

    with client.websocket_connect("/ws/fan") as websocket:
        assert websocket.receive_json() == state_of(client)


def test_a_fan_joining_mid_show_catches_up(
    client: TestClient, clk: MutableClock, show_id: int
) -> None:
    arm(client, show_id)
    clk.now = 2_000
    assert start(client).status_code == 200
    clk.now = 6_000

    with client.websocket_connect("/ws/fan") as websocket:
        snapshot = websocket.receive_json()

    assert snapshot["state"] == "running"
    assert snapshot["t0"] == 5_000
    assert snapshot["show_name"] == "demo"


def test_arm_start_stop_and_disarm_are_broadcast(
    client: TestClient, clk: MutableClock, show_id: int
) -> None:
    clk.now = 10_000

    with client.websocket_connect("/ws/fan") as websocket:
        assert websocket.receive_json() == IDLE_SNAPSHOT

        arm(client, show_id)
        assert websocket.receive_json()["state"] == "armed"

        assert start(client).status_code == 200
        starting = websocket.receive_json()
        assert starting["state"] == "starting"
        assert starting["t0"] == 13_000

        client.post("/api/admin/live/stop")
        assert websocket.receive_json() == {"type": "stop"}
        stopped = websocket.receive_json()
        assert stopped["state"] == "armed"
        assert stopped["t0"] is None

        client.post("/api/admin/live/disarm")
        assert websocket.receive_json() == IDLE_SNAPSHOT
