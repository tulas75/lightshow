import pytest
from fastapi.testclient import TestClient

from lightshow import __version__
from lightshow.app import create_app
from lightshow.config import Settings


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(Settings(database_url="sqlite://")))


def test_healthz(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_fan_page_is_served_at_root(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "Waiting for the show" in response.text


def test_fan_pwa_files(client: TestClient) -> None:
    assert client.get("/manifest.webmanifest").json()["start_url"] == "/"
    assert client.get("/sw.js").status_code == 200


def test_admin_page(client: TestClient) -> None:
    response = client.get("/admin/")
    assert response.status_code == 200
    assert "lightshow admin" in response.text


def test_unknown_path_is_404(client: TestClient) -> None:
    assert client.get("/nope").status_code == 404


def test_settings_read_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIGHTSHOW_PORT", "9123")
    assert Settings().port == 9123
