"""Tests for the fan WebSocket, the fan hub and the admin fan count."""

import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from lightshow.app import create_app
from lightshow.auth import SESSION_COOKIE_NAME, create_session_token, hash_password
from lightshow.config import Settings
from lightshow.live import FanHub, clock

PASSWORD = "correct horse battery staple"
SECRET = "x" * 32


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


class ScriptedClock:
    """A server clock that hands out the given times in order, then repeats the last one."""

    def __init__(self, *times: int) -> None:
        self._times = list(times)

    def __call__(self) -> int:
        if len(self._times) > 1:
            return self._times.pop(0)
        return self._times[0]


def fake_clock(monkeypatch: pytest.MonkeyPatch, *times: int) -> None:
    monkeypatch.setattr(clock, "server_now_ms", ScriptedClock(*times))


def test_ping_is_answered_with_a_pong(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    # The idle state frame sent on connect never reads the clock, so t1/t2 are the first stamps.
    fake_clock(monkeypatch, 11_002, 11_003)

    with client.websocket_connect("/ws/fan") as websocket:
        assert websocket.receive_json() == {
            "type": "state",
            "state": "idle",
            "show_name": None,
            "timeline": None,
            "t0": None,
        }
        websocket.send_text(json.dumps({"type": "ping", "t0": 10_000}))

        assert websocket.receive_json() == {
            "type": "pong",
            "t0": 10_000,
            "t1": 11_002,
            "t2": 11_003,
        }


def test_a_fractional_t0_is_echoed_unchanged(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The idle state frame on connect reads no clock, so t1 and t2 are the first two stamps.
    fake_clock(monkeypatch, 500, 502)

    with client.websocket_connect("/ws/fan") as websocket:
        websocket.receive_json()
        websocket.send_text(json.dumps({"type": "ping", "t0": 1_234.5}))

        reply = websocket.receive_json()

    assert reply["t0"] == 1_234.5
    assert reply["t1"] == 500
    assert reply["t2"] == 502


@pytest.mark.parametrize(
    ("text", "detail"),
    [
        ("not json", "invalid json"),
        ("{", "invalid json"),
        ("[1, 2]", "expected a JSON object"),
        ('"hello"', "expected a JSON object"),
        ("3", "expected a JSON object"),
        ("{}", "unknown message type"),
        ('{"type": "pong"}', "unknown message type"),
        ('{"type": 7}', "unknown message type"),
        ('{"type": ["ping"]}', "unknown message type"),
        ('{"type": "ping"}', "ping needs a numeric t0"),
        ('{"type": "ping", "t0": "soon"}', "ping needs a numeric t0"),
        ('{"type": "ping", "t0": null}', "ping needs a numeric t0"),
        ('{"type": "ping", "t0": true}', "ping needs a numeric t0"),
    ],
)
def test_bad_messages_get_an_error_and_the_socket_stays_open(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    detail: str,
) -> None:
    # The idle state frame on connect reads no clock: one stamp for the bad message, then t1/t2.
    fake_clock(monkeypatch, 700, 701, 702)

    with client.websocket_connect("/ws/fan") as websocket:
        websocket.receive_json()
        websocket.send_text(text)
        assert websocket.receive_json() == {"type": "error", "detail": detail}

        websocket.send_text(json.dumps({"type": "ping", "t0": 1}))
        assert websocket.receive_json() == {"type": "pong", "t0": 1, "t1": 701, "t2": 702}


def test_a_connected_fan_is_counted_until_it_leaves(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The state frame on connect reads no clock; t1/t2 of the ping reuse the last stamp.
    fake_clock(monkeypatch, 100, 101)
    assert client.get("/api/admin/live/fans").json() == {"connected": 0}

    with client.websocket_connect("/ws/fan") as websocket:
        websocket.receive_json()
        websocket.send_text(json.dumps({"type": "ping", "t0": 0}))
        websocket.receive_json()
        assert client.get("/api/admin/live/fans").json() == {"connected": 1}

    assert client.get("/api/admin/live/fans").json() == {"connected": 0}


def test_two_fans_are_counted(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    # Each connect sends an idle state frame, which never reads the clock.
    fake_clock(monkeypatch, 100, 101)

    with client.websocket_connect("/ws/fan") as first:
        first.receive_json()
        first.send_text(json.dumps({"type": "ping", "t0": 0}))
        first.receive_json()
        with client.websocket_connect("/ws/fan") as second:
            second.receive_json()
            second.send_text(json.dumps({"type": "ping", "t0": 0}))
            second.receive_json()
            assert client.get("/api/admin/live/fans").json() == {"connected": 2}

        assert client.get("/api/admin/live/fans").json() == {"connected": 1}

    assert client.get("/api/admin/live/fans").json() == {"connected": 0}


def test_fan_count_requires_admin(anonymous_client: TestClient) -> None:
    response = anonymous_client.get("/api/admin/live/fans")

    assert response.status_code == 401
    assert response.json() == {"detail": "not authenticated"}


class StubSocket:
    """A fan socket that records what it was sent, or fails like a dead connection."""

    def __init__(self, *, fail: bool = False) -> None:
        self.sent: list[str] = []
        self._fail = fail

    async def send_text(self, data: str) -> None:
        if self._fail:
            raise RuntimeError("gone")
        self.sent.append(data)


async def test_broadcast_sends_json_to_every_socket() -> None:
    hub = FanHub()
    first, second = StubSocket(), StubSocket()
    hub.register(first)
    hub.register(second)

    await hub.broadcast({"type": "start", "start_at": 1_234})

    assert [json.loads(text) for text in first.sent] == [{"type": "start", "start_at": 1_234}]
    assert second.sent == first.sent


async def test_broadcast_drops_a_failing_socket_and_keeps_going() -> None:
    hub = FanHub()
    dead, alive = StubSocket(fail=True), StubSocket()
    hub.register(dead)
    hub.register(alive)

    await hub.broadcast({"type": "start"})

    assert hub.count == 1
    assert [json.loads(text) for text in alive.sent] == [{"type": "start"}]


def test_unregistering_twice_is_safe() -> None:
    hub = FanHub()
    socket = StubSocket()
    hub.register(socket)
    assert hub.count == 1

    hub.unregister(socket)
    hub.unregister(socket)

    assert hub.count == 0
