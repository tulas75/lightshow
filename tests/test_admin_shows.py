from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lightshow.app import create_app
from lightshow.auth import SESSION_COOKIE_NAME, create_session_token, hash_password
from lightshow.config import Settings
from lightshow.shows import Show, compile_show, utc_now

PASSWORD = "correct horse battery staple"
SECRET = "x" * 32

OPENER = {
    "name": "opener",
    "bpm": 120,
    "beats_per_bar": 4,
    "blocks": [{"start_bar": 1, "bars": 2, "effect": {"type": "on"}}],
}

CLOSER = {
    "name": "closer",
    "bpm": 140,
    "blocks": [{"start_bar": 1, "bars": 1, "effect": {"type": "pulse", "duty": 0.5}}],
}

OVERLAPPING = {
    "name": "clash",
    "bpm": 120,
    "blocks": [
        {"start_bar": 1, "bars": 4, "effect": {"type": "on"}},
        {"start_bar": 4, "bars": 1, "effect": {"type": "off"}},
    ],
}


@pytest.fixture(scope="module")
def password_hash() -> str:
    return hash_password(PASSWORD)


def make_settings(password_hash: str, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": "sqlite://",
        "admin_password_hash": password_hash,
        "secret_key": SECRET,
    }
    values.update(overrides)
    return Settings(**values)  # pyright: ignore[reportArgumentType]


@contextmanager
def admin_client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as client:
        client.cookies.set(SESSION_COOKIE_NAME, create_session_token(settings, "admin"))
        yield client


@pytest.fixture
def client(password_hash: str) -> Iterator[TestClient]:
    with admin_client(make_settings(password_hash)) as client:
        yield client


@pytest.fixture
def anonymous_client(password_hash: str) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(password_hash))) as client:
        yield client


def create(client: TestClient, payload: dict[str, object]) -> int:
    response = client.post("/api/admin/shows/", json=payload)
    assert response.status_code == 201, response.text
    show_id: int = response.json()["id"]
    return show_id


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/admin/shows/"),
        ("post", "/api/admin/shows/"),
        ("get", "/api/admin/shows/1"),
        ("put", "/api/admin/shows/1"),
        ("delete", "/api/admin/shows/1"),
        ("get", "/api/admin/shows/1/timeline"),
    ],
)
def test_every_route_requires_admin(anonymous_client: TestClient, method: str, path: str) -> None:
    response = anonymous_client.request(method.upper(), path, json=OPENER)

    assert response.status_code == 401
    assert response.json() == {"detail": "not authenticated"}


def test_create_and_read_a_show(client: TestClient) -> None:
    response = client.post("/api/admin/shows/", json=OPENER)

    assert response.status_code == 201
    body = response.json()
    assert isinstance(body["id"], int)
    assert body["show"] == Show.model_validate(OPENER).model_dump(mode="json")

    assert client.get(f"/api/admin/shows/{body['id']}").json() == body


def test_list_returns_summaries_sorted_by_name(client: TestClient) -> None:
    create(client, CLOSER)
    create(client, OPENER)

    summaries = client.get("/api/admin/shows/").json()

    assert [summary["name"] for summary in summaries] == ["closer", "opener"]
    for summary, payload in zip(summaries, [CLOSER, OPENER], strict=True):
        show = Show.model_validate(payload)
        assert isinstance(summary["id"], int)
        assert summary["bpm"] == show.bpm
        assert summary["blocks"] == len(show.blocks)
        assert summary["duration_ms"] == compile_show(show).duration_ms
        assert datetime.fromisoformat(summary["updated_at"]).tzinfo is None


def test_timeline_route_compiles_the_stored_show(client: TestClient) -> None:
    show_id = create(client, CLOSER)

    response = client.get(f"/api/admin/shows/{show_id}/timeline")

    assert response.status_code == 200
    assert response.json() == compile_show(Show.model_validate(CLOSER)).model_dump()


def test_put_replaces_the_show_and_may_rename_it(client: TestClient) -> None:
    show_id = create(client, OPENER)

    response = client.put(f"/api/admin/shows/{show_id}", json=CLOSER)

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == show_id
    assert body["show"] == Show.model_validate(CLOSER).model_dump(mode="json")
    assert client.get(f"/api/admin/shows/{show_id}").json() == body
    assert [summary["name"] for summary in client.get("/api/admin/shows/").json()] == ["closer"]


def test_put_without_a_rename_is_fine(client: TestClient) -> None:
    show_id = create(client, OPENER)
    changed = {**OPENER, "bpm": 90}

    response = client.put(f"/api/admin/shows/{show_id}", json=changed)

    assert response.status_code == 200
    assert response.json()["show"]["bpm"] == 90


def test_put_refreshes_updated_at(client: TestClient) -> None:
    show_id = create(client, OPENER)
    before = client.get("/api/admin/shows/").json()[0]["updated_at"]

    client.put(f"/api/admin/shows/{show_id}", json={**OPENER, "bpm": 90})

    updated_at = datetime.fromisoformat(client.get("/api/admin/shows/").json()[0]["updated_at"])
    assert updated_at.tzinfo is None
    assert updated_at >= datetime.fromisoformat(before)
    assert abs((utc_now() - updated_at).total_seconds()) < 30


def test_delete_removes_the_show(client: TestClient) -> None:
    show_id = create(client, OPENER)

    response = client.delete(f"/api/admin/shows/{show_id}")

    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/api/admin/shows/{show_id}").status_code == 404
    assert client.get("/api/admin/shows/").json() == []


@pytest.mark.parametrize(
    ("method", "suffix"),
    [
        ("get", ""),
        ("put", ""),
        ("delete", ""),
        ("get", "/timeline"),
    ],
)
def test_unknown_show_is_404(client: TestClient, method: str, suffix: str) -> None:
    response = client.request(method.upper(), f"/api/admin/shows/999{suffix}", json=OPENER)

    assert response.status_code == 404
    assert response.json() == {"detail": "show not found"}


@pytest.mark.parametrize(
    "payload",
    [
        {**OPENER, "bpm": 10},
        {**OPENER, "blocks": []},
        {**OPENER, "blocks": [{"start_bar": 1, "bars": 1, "effect": {"type": "strobe"}}]},
        {**OPENER, "blocks": [{"start_bar": 1, "bars": 1, "effect": {"type": "on", "duty": 0.5}}]},
    ],
)
def test_invalid_shows_are_rejected(client: TestClient, payload: dict[str, object]) -> None:
    assert client.post("/api/admin/shows/", json=payload).status_code == 422
    assert client.get("/api/admin/shows/").json() == []


def test_overlapping_blocks_are_rejected_before_storing(client: TestClient) -> None:
    response = client.post("/api/admin/shows/", json=OVERLAPPING)

    assert response.status_code == 422
    assert "overlapping blocks" in response.json()["detail"]
    assert client.get("/api/admin/shows/").json() == []


def test_put_rejects_a_bad_layout_and_keeps_the_stored_show(client: TestClient) -> None:
    show_id = create(client, OPENER)

    response = client.put(f"/api/admin/shows/{show_id}", json=OVERLAPPING)

    assert response.status_code == 422
    assert client.get(f"/api/admin/shows/{show_id}").json()["show"] == Show.model_validate(
        OPENER
    ).model_dump(mode="json")


def test_duplicate_names_conflict(client: TestClient) -> None:
    create(client, OPENER)

    response = client.post("/api/admin/shows/", json=OPENER)

    assert response.status_code == 409
    assert "opener" in response.json()["detail"]
    assert len(client.get("/api/admin/shows/").json()) == 1


def test_rename_onto_another_shows_name_conflicts(client: TestClient) -> None:
    create(client, OPENER)
    closer_id = create(client, CLOSER)

    response = client.put(f"/api/admin/shows/{closer_id}", json={**CLOSER, "name": "opener"})

    assert response.status_code == 409
    assert client.get(f"/api/admin/shows/{closer_id}").json()["show"]["name"] == "closer"


def test_shows_survive_a_restart(tmp_path: Path, password_hash: str) -> None:
    settings = make_settings(
        password_hash, database_url=f"sqlite:///{tmp_path / 'lightshow-test.db'}"
    )

    with admin_client(settings) as client:
        show_id = create(client, OPENER)
        show = client.get(f"/api/admin/shows/{show_id}").json()["show"]

    # A fresh app on the same file: the engine was disposed on shutdown, so it reopens cleanly.
    with admin_client(settings) as client:
        assert client.get(f"/api/admin/shows/{show_id}").json()["show"] == show
        assert [summary["name"] for summary in client.get("/api/admin/shows/").json()] == ["opener"]
