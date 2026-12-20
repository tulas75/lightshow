from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient

from lightshow.__main__ import main
from lightshow.app import create_app
from lightshow.auth import (
    ALGORITHM,
    SESSION_COOKIE_NAME,
    create_session_token,
    hash_password,
    login_enabled,
    verify_password,
)
from lightshow.config import Settings

PASSWORD = "correct horse battery staple"
SECRET = "x" * 32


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


@pytest.fixture
def client(password_hash: str) -> TestClient:
    return TestClient(create_app(make_settings(password_hash)))


@pytest.fixture
def disabled_client() -> TestClient:
    return TestClient(create_app(Settings(database_url="sqlite://")))


def test_hash_and_verify_round_trip(password_hash: str) -> None:
    assert password_hash.startswith("$argon2")
    assert verify_password(PASSWORD, password_hash) is True
    assert verify_password("not the password", password_hash) is False


def test_verify_rejects_a_malformed_hash() -> None:
    assert verify_password(PASSWORD, "plainly-not-a-hash") is False
    assert verify_password(PASSWORD, "") is False


def test_login_enabled_needs_a_hash_and_a_long_secret(password_hash: str) -> None:
    assert login_enabled(make_settings(password_hash)) is True
    assert login_enabled(make_settings("")) is False
    assert login_enabled(make_settings(password_hash, secret_key="")) is False
    assert login_enabled(make_settings(password_hash, secret_key="x" * 31)) is False
    assert login_enabled(make_settings(password_hash, secret_key="x" * 32)) is True


def test_session_token_carries_subject_and_expiry(password_hash: str) -> None:
    settings = make_settings(password_hash, session_ttl_minutes=30)
    now = datetime.now(UTC).replace(microsecond=0)
    token = create_session_token(settings, "admin", now=now)

    payload = jwt.decode(token, SECRET, algorithms=[ALGORITHM])
    assert payload["sub"] == "admin"
    assert payload["iat"] == int(now.timestamp())
    assert payload["exp"] == int((now + timedelta(minutes=30)).timestamp())


def test_require_admin_accepts_a_valid_cookie(client: TestClient, password_hash: str) -> None:
    token = create_session_token(make_settings(password_hash), "admin")
    client.cookies.set(SESSION_COOKIE_NAME, token)

    response = client.get("/api/admin/me")
    assert response.status_code == 200
    assert response.json() == {"username": "admin"}


def test_require_admin_rejects_an_expired_cookie(client: TestClient, password_hash: str) -> None:
    settings = make_settings(password_hash)
    long_ago = datetime.now(UTC) - timedelta(days=30)
    client.cookies.set(SESSION_COOKIE_NAME, create_session_token(settings, "admin", now=long_ago))

    response = client.get("/api/admin/me")
    assert response.status_code == 401
    assert response.json() == {"detail": "not authenticated"}


def test_require_admin_rejects_a_bad_signature(client: TestClient, password_hash: str) -> None:
    other = make_settings(password_hash, secret_key="y" * 40)
    client.cookies.set(SESSION_COOKIE_NAME, create_session_token(other, "admin"))

    assert client.get("/api/admin/me").status_code == 401


def test_require_admin_rejects_garbage_and_missing_cookies(
    client: TestClient, password_hash: str
) -> None:
    assert client.get("/api/admin/me").status_code == 401

    client.cookies.set(SESSION_COOKIE_NAME, "not.a.token")
    assert client.get("/api/admin/me").status_code == 401


def test_require_admin_rejects_another_username(client: TestClient, password_hash: str) -> None:
    settings = make_settings(password_hash)
    client.cookies.set(SESSION_COOKIE_NAME, create_session_token(settings, "someone-else"))

    assert client.get("/api/admin/me").status_code == 401


def test_require_admin_rejects_a_renamed_admin(client: TestClient, password_hash: str) -> None:
    settings = make_settings(password_hash)
    token = create_session_token(settings, "admin")
    renamed = TestClient(create_app(make_settings(password_hash, admin_username="boss")))
    renamed.cookies.set(SESSION_COOKIE_NAME, token)

    assert renamed.get("/api/admin/me").status_code == 401


def test_require_admin_rejects_an_empty_secret(password_hash: str) -> None:
    settings = make_settings(password_hash, secret_key="")
    now = datetime.now(UTC)
    claims = {"sub": "admin", "iat": now, "exp": now + timedelta(minutes=30)}
    token = jwt.encode(claims, "z" * 32, algorithm=ALGORITHM)
    client = TestClient(create_app(settings))
    client.cookies.set(SESSION_COOKIE_NAME, token)

    assert client.get("/api/admin/me").status_code == 401


def test_require_admin_requires_sub_iat_and_exp(client: TestClient, password_hash: str) -> None:
    token = jwt.encode({"sub": "admin"}, SECRET, algorithm=ALGORITHM)
    client.cookies.set(SESSION_COOKIE_NAME, token)

    assert client.get("/api/admin/me").status_code == 401


def test_login_sets_a_session_cookie(client: TestClient, password_hash: str) -> None:
    response = client.post("/api/admin/login", json={"username": "admin", "password": PASSWORD})

    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE_NAME}=")
    assert "httponly" in cookie.lower()
    assert "samesite=strict" in cookie.lower()
    assert "path=/" in cookie.lower()
    assert "max-age=43200" in cookie.lower()
    assert "secure" not in cookie.lower()

    assert client.get("/api/admin/me").json() == {"username": "admin"}


def test_login_cookie_is_secure_when_configured(password_hash: str) -> None:
    client = TestClient(create_app(make_settings(password_hash, cookie_secure=True)))
    response = client.post("/api/admin/login", json={"username": "admin", "password": PASSWORD})

    assert response.status_code == 204
    assert "secure" in response.headers["set-cookie"].lower()


@pytest.mark.parametrize(
    ("username", "password"),
    [("admin", "wrong"), ("nobody", PASSWORD), ("", "")],
)
def test_login_failures_all_look_the_same(client: TestClient, username: str, password: str) -> None:
    response = client.post("/api/admin/login", json={"username": username, "password": password})

    assert response.status_code == 401
    assert response.json() == {"detail": "invalid credentials"}
    assert "set-cookie" not in response.headers


def test_login_is_disabled_without_a_password_hash(disabled_client: TestClient) -> None:
    response = disabled_client.post(
        "/api/admin/login", json={"username": "admin", "password": PASSWORD}
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "invalid credentials"}


def test_login_is_disabled_without_a_long_secret(password_hash: str) -> None:
    client = TestClient(create_app(make_settings(password_hash, secret_key="too-short")))
    response = client.post("/api/admin/login", json={"username": "admin", "password": PASSWORD})

    assert response.status_code == 401
    assert response.json() == {"detail": "invalid credentials"}


def test_login_respects_a_custom_admin_username(password_hash: str) -> None:
    client = TestClient(create_app(make_settings(password_hash, admin_username="boss")))
    assert (
        client.post(
            "/api/admin/login", json={"username": "admin", "password": PASSWORD}
        ).status_code
        == 401
    )

    ok = client.post("/api/admin/login", json={"username": "boss", "password": PASSWORD})
    assert ok.status_code == 204
    assert client.get("/api/admin/me").json() == {"username": "boss"}


def test_login_max_age_follows_the_session_ttl(password_hash: str) -> None:
    client = TestClient(create_app(make_settings(password_hash, session_ttl_minutes=15)))
    response = client.post("/api/admin/login", json={"username": "admin", "password": PASSWORD})

    assert "max-age=900" in response.headers["set-cookie"].lower()


def test_logout_clears_the_cookie(client: TestClient, password_hash: str) -> None:
    client.post("/api/admin/login", json={"username": "admin", "password": PASSWORD})

    response = client.post("/api/admin/logout")
    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f'{SESSION_COOKIE_NAME}=""') or cookie.startswith(
        f"{SESSION_COOKIE_NAME}=;"
    )
    assert "max-age=0" in cookie.lower()


def test_logout_without_a_session_is_fine(disabled_client: TestClient) -> None:
    assert disabled_client.post("/api/admin/logout").status_code == 204


def test_admin_routes_win_over_the_static_mounts(disabled_client: TestClient) -> None:
    assert disabled_client.get("/api/admin/me").status_code == 401


def test_session_ttl_is_bounded() -> None:
    with pytest.raises(ValueError):
        Settings(database_url="sqlite://", session_ttl_minutes=1)
    with pytest.raises(ValueError):
        Settings(database_url="sqlite://", session_ttl_minutes=20000)


def test_settings_read_the_admin_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIGHTSHOW_ADMIN_USERNAME", "boss")
    monkeypatch.setenv("LIGHTSHOW_ADMIN_PASSWORD_HASH", "$argon2id$dummy")
    monkeypatch.setenv("LIGHTSHOW_SECRET_KEY", SECRET)
    monkeypatch.setenv("LIGHTSHOW_SESSION_TTL_MINUTES", "60")
    monkeypatch.setenv("LIGHTSHOW_COOKIE_SECURE", "true")

    settings = Settings(_env_file=None)  # pyright: ignore[reportCallIssue]
    assert settings.admin_username == "boss"
    assert settings.admin_password_hash == "$argon2id$dummy"
    assert settings.secret_key.get_secret_value() == SECRET
    assert settings.session_ttl_minutes == 60
    assert settings.cookie_secure is True


def test_secret_key_is_not_leaked_in_repr() -> None:
    settings = make_settings("", secret_key=SECRET)
    assert SECRET not in repr(settings)


def test_hash_password_command_prints_a_hash(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    answers = iter(["s3cret", "s3cret"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))

    main(["hash-password"])
    printed = capsys.readouterr().out.strip()
    assert printed.startswith("$argon2")
    assert verify_password("s3cret", printed) is True


def test_hash_password_command_rejects_a_mismatch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    answers = iter(["one", "other"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))

    with pytest.raises(SystemExit) as excinfo:
        main(["hash-password"])
    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "match" in captured.err.lower()
