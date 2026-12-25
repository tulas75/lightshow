"""Tests for the static fan page: the shell, the player module and the service worker."""

import pytest
from fastapi.testclient import TestClient

from lightshow.app import create_app
from lightshow.config import Settings


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(Settings(database_url="sqlite://")))


def test_index_has_the_player_controls(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert 'id="light"' in response.text
    assert 'id="mode"' in response.text
    assert 'id="status"' in response.text
    assert '<button id="join" type="button">' in response.text
    assert "disabled" not in response.text


def test_index_loads_the_player_module(client: TestClient) -> None:
    response = client.get("/")
    assert '<script type="module" src="/player.js"></script>' in response.text
    assert "Waiting for the show" in response.text


def test_player_module_is_served(client: TestClient) -> None:
    response = client.get("/player.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert response.text.startswith("/**")


def test_player_exports_the_pure_helpers(client: TestClient) -> None:
    body = client.get("/player.js").text
    for helper in (
        "export function estimateOffset(samples)",
        "export function lightAt(cues, showMs)",
        "export function showMsAt(nowMs, offsetMs, t0Ms)",
        "export function backoffMs(attempt)",
        "export function createSerialSwitch(apply)",
        "get pending",
    ):
        assert helper in body


def test_player_constants_match_the_plan(client: TestClient) -> None:
    body = client.get("/player.js").text
    assert "export const PING_COUNT = 8;" in body
    assert "export const PING_SPACING_MS = 100;" in body
    assert "export const PING_INTERVAL_MS = 10_000;" in body
    assert "export const MAX_SAMPLES = 16;" in body
    assert "lightshow.live.clock.estimate_offset" in body
    assert "/ws/fan" in body
    assert "applyConstraints" in body
    assert 'request("screen")' in body


def test_player_serialises_the_torch_and_falls_back_to_the_screen(client: TestClient) -> None:
    body = client.get("/player.js").text
    assert "const TORCH_FAILURE_LIMIT = 3;" in body
    assert "Mode: screen (torch failed)" in body
    assert 'cameraTrack.readyState === "ended"' in body
    assert 'cameraTrack?.addEventListener?.("ended"' in body


def test_service_worker_caches_the_player_shell(client: TestClient) -> None:
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert '"/player.js"' in response.text
    assert '"/stand.js"' in response.text
    assert '"/"' in response.text
    assert '"/manifest.webmanifest"' in response.text


def test_service_worker_cache_version_is_bumped(client: TestClient) -> None:
    body = client.get("/sw.js").text
    assert 'const CACHE = "lightshow-shell-v4";' in body
    assert "v3" not in body


def test_stand_is_served_and_follows_the_player_phase(client: TestClient) -> None:
    assert '<body data-phase="join">' in client.get("/").text
    assert "setPhase(state);" in client.get("/player.js").text
    response = client.get("/stand.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert "data-phase" in response.text
