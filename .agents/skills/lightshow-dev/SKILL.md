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

- `src/lightshow/app.py`: `create_app(settings)`. Register API routes before the static mounts:
  the `/` mount catches every path left over.
- `src/lightshow/config.py`: `Settings`, env prefix `LIGHTSHOW_`.
- `src/lightshow/shows/`: show blocks and the timeline compiler. Pure Python, no I/O.
- `src/lightshow/live/`: fan WebSockets, clock sync, start/stop broadcast.
- `src/lightshow/api/`: admin and fan routes, one `APIRouter` per module.
- `src/lightshow/static/fan/` and `static/admin/`: plain HTML and JavaScript.
- `tests/`: pytest; `asyncio_mode = "auto"`. Use `TestClient(create_app(Settings(...)))`.

## Rules

- No Node tooling and no frontend build step: the JavaScript stays small and plain. Put logic
  that needs testing (timing maths, compiling cues) in Python.
- Tests run offline: no network, no real database file. Use `Settings(database_url="sqlite://")`
  or `tmp_path`.
- One admin user, configured by environment variables. Fans never log in.
- Cues are at least 150 ms apart (torch hardware limit).
- Do not add or change dependencies on your own: ask for confirmation.
