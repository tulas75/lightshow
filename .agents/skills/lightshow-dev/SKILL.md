---
name: lightshow-dev
description: Use for any change to lightshow. Repository layout, the exact test, lint and type-check commands, and the rules every change must follow.
metadata:
  tracked_globs: "pyproject.toml src/lightshow/app.py src/lightshow/config.py src/lightshow/__main__.py tests/test_app.py"
---
# Working on lightshow

lightshow is a FastAPI backend plus two static pages. Read `docs/architecture.md` first: it
explains the timeline, clock sync and the start signal.

## Checks (all must pass)

```sh
python -m pytest -q
ruff check .
ruff format --check .
pyright
```

## Layout

- `src/lightshow/app.py`: `create_app(settings)`. It stores the settings on `app.state.settings`,
  the SQLAlchemy engine on `app.state.engine` (`make_engine(settings.database_url)`), the
  connected-fan registry on `app.state.fan_hub` (`FanHub()`) and the live-show control on
  `app.state.live` (`LiveShow()`) — routes read all of them from there, never from a module
  global — passes `lifespan=lifespan` to `FastAPI`, and registers API routers
  before the static mounts: the `/` mount catches every path left over.
- `src/lightshow/config.py`: `Settings`, env prefix `LIGHTSHOW_`, `extra="ignore"`. Known
  variables are documented in `.env.example` — update it with every new setting.
- `src/lightshow/auth.py`: password hashing, session tokens and the `require_admin` dependency.
  See the `lightshow-admin-auth` skill for its rules.
- `src/lightshow/db.py`: `make_engine`, the `get_session` dependency (`SessionDep`) and the
  `lifespan` that runs `create_all`. See the `lightshow-show-storage` skill.
- `src/lightshow/shows/`: show blocks and the timeline compiler (pure Python, no I/O), plus
  `store.py`, which declares the SQLite table a show is saved in. See the `show-compiler` and
  `lightshow-show-storage` skills.
- `src/lightshow/live/`: fan WebSockets, clock sync, the in-memory `LiveShow` (which show is
  armed, its `t0`, the derived state) and the broadcast to the fans. See the
  `lightshow-fan-clock` and `lightshow-live-control` skills.
- `src/lightshow/api/`: admin and fan routes, one `APIRouter` per module (`admin_auth.py` owns
  `/api/admin/login`, `/logout`, `/me`; `admin_shows.py` owns `/api/admin/shows`;
  `admin_live.py` owns `/api/admin/live` — the fan count plus arm/start/stop/disarm; `fan.py`
  owns `WS /ws/fan` and the public `GET /api/live/state`).
- `src/lightshow/static/fan/` and `static/admin/`: plain HTML and JavaScript.
- `tests/`: pytest; `asyncio_mode = "auto"`. Use `TestClient(create_app(Settings(...)))`, and
  wrap database-touching tests in `with TestClient(...) as client:` — the tables are created by
  the lifespan, which only runs inside that context manager. Admin tests need
  `admin_password_hash=hash_password(...)` plus a `secret_key` of at least 32 characters,
  otherwise login is disabled and every `/api/admin` call answers 401. WebSocket tests use
  `client.websocket_connect(...)`, consume the live-state frame the socket sends on connect
  before sending anything, and pin the clock with
  `monkeypatch.setattr(clock, "server_now_ms", ...)` on the module `lightshow.live.clock`.

## Rules

- No Node tooling and no frontend build step: the JavaScript stays small and plain. Put logic
  that needs testing (timing maths, compiling cues) in Python.
- Tests run offline: no network, no real database file. Use `Settings(database_url="sqlite://")`
  or `tmp_path`.
- One admin user, configured by environment variables; fans never log in. Admin routes are
  protected with `Depends(require_admin)` and the session cookie — never a token in a query
  string or header. Make a hash with `python -m lightshow hash-password` (never write a
  plaintext password into settings or `.env.example`).
- Cues are at least 150 ms apart (torch hardware limit).
- Do not add or change dependencies on your own: ask for confirmation.
