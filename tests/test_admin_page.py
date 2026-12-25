"""Tests for the static admin page: the shell, the admin module and the stylesheet."""

import pytest
from fastapi.testclient import TestClient

from lightshow.app import create_app
from lightshow.config import Settings


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(Settings(database_url="sqlite://")))


def test_admin_page_is_public_and_keeps_its_heading(client: TestClient) -> None:
    response = client.get("/admin/")

    assert response.status_code == 200
    assert "<h1>lightshow admin</h1>" in response.text


def test_index_has_the_login_controls(client: TestClient) -> None:
    body = client.get("/admin/").text

    assert '<form id="login">' in body
    assert 'id="login-username"' in body
    assert 'id="login-password"' in body
    assert 'type="password"' in body
    assert 'id="login-submit"' in body
    assert 'id="login-status"' in body
    assert '<button id="logout" type="button">' in body
    assert 'id="whoami"' in body
    assert 'id="app"' in body


def test_index_has_the_show_planner_controls(client: TestClient) -> None:
    body = client.get("/admin/").text

    for element in (
        'id="new-show"',
        'id="show-list"',
        'id="editor"',
        'id="show-name"',
        'id="show-bpm"',
        'id="show-beats-per-bar"',
        'id="show-blocks"',
        'id="preview"',
        'id="save"',
        'id="editor-message"',
    ):
        assert element in body


def test_index_has_the_live_controls(client: TestClient) -> None:
    body = client.get("/admin/").text

    assert 'id="armed-show"' in body
    assert 'id="live-state"' in body
    assert 'id="fans"' in body
    assert '<input id="track" type="file" accept="audio/*">' in body
    assert '<audio id="audio" controls>' in body
    assert '<button id="start" type="button" disabled>' in body
    assert 'id="stop"' in body
    assert 'id="disarm"' in body
    assert 'id="clock"' in body


def test_index_loads_the_admin_assets(client: TestClient) -> None:
    body = client.get("/admin/").text

    assert '<link rel="stylesheet" href="/admin/admin.css">' in body
    assert '<script type="module" src="/admin/admin.js"></script>' in body


def test_admin_module_is_served(client: TestClient) -> None:
    response = client.get("/admin/admin.js")

    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert response.text.startswith("/**")


def test_admin_module_reuses_the_fan_player_clock(client: TestClient) -> None:
    body = client.get("/admin/admin.js").text

    assert (
        "import { estimateOffset, MAX_SAMPLES, PING_COUNT, PING_INTERVAL_MS, PING_SPACING_MS } "
        'from "/player.js";'
    ) in body
    assert "console.warn" in body
    assert "/ws/fan" in body
    assert "PING_SPACING_MS" in body


def test_admin_module_talks_to_the_admin_api(client: TestClient) -> None:
    body = client.get("/admin/admin.js").text

    for path in (
        "/api/admin/me",
        "/api/admin/login",
        "/api/admin/logout",
        "/api/admin/shows/",
        "/timeline",
        "/api/admin/live/fans",
        "/api/admin/live/arm",
        "/api/admin/live/disarm",
        "/api/admin/live/start",
        "/api/admin/live/stop",
    ):
        assert path in body


def test_admin_module_handles_login_errors_and_the_editor(client: TestClient) -> None:
    body = client.get("/admin/admin.js").text

    assert "invalid credentials" in body
    assert "confirm(" in body
    assert "JSON.parse" in body
    assert "save first" in body
    assert "createObjectURL" in body
    assert "revokeObjectURL" in body


def test_stylesheet_is_served(client: TestClient) -> None:
    response = client.get("/admin/admin.css")

    assert response.status_code == 200
    assert "css" in response.headers["content-type"]


def test_admin_page_draws_the_shows_and_unlocks_phone_audio(client: TestClient) -> None:
    body = client.get("/admin/").text
    assert 'id="live-score"' in body
    assert 'id="editor-score"' in body
    module = client.get("/admin/admin.js").text
    assert "drawEditorScore" in module
    assert "unlockAudio().catch(warn)" in module
