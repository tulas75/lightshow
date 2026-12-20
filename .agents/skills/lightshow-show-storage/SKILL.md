---
name: lightshow-show-storage
description: Use when changing how shows are persisted (the SQLModel `shows` table in shows/store.py, the engine/session/lifespan in db.py) or the admin show CRUD routes in api/admin_shows.py.
metadata:
  tracked_globs: "src/lightshow/db.py src/lightshow/shows/store.py src/lightshow/api/admin_shows.py tests/test_admin_shows.py"
---
# Show storage and the admin show API

Shows live in SQLite, one row per show; the admin CRUD routes read and write them through SQLModel
sessions. `store.py` declares the table and never opens a connection, `db.py` owns the engine and
the session dependency, `api/admin_shows.py` owns the HTTP surface.

## Table (`shows/store.py`)

- `ShowRecord`, `__tablename__ = "shows"`: `id` primary key, `name` (`index=True, unique=True`),
  `data` (`sa_column=Column(JSON, nullable=False)`), `created_at`, `updated_at`. A field with
  `sa_column` cannot take any other sqlmodel kwargs — that is why `data` has no Python default.
- The two timestamps are annotated `pydantic.NaiveDatetime`, not `datetime`: the installed
  sqlmodel (0.0.51) maps plain `datetime` to a timezone-aware `UTCDateTime` column that *rejects*
  naive values at insert. `utc_now()` returns naive UTC (`datetime.now(UTC).replace(tzinfo=None)`)
  because SQLite drops `tzinfo`; the pair is what makes naive-UTC storage round-trip. Keep both in
  step. `updated_at` is set explicitly by the PUT handler — there is no `onupdate`.
- `__tablename__` needs `# pyright: ignore[reportAssignmentType]` (SQLAlchemy's `declared_attr`).
- `show_of(record) -> Show` is `Show.model_validate(record.data)`; writes store
  `show.model_dump(mode="json")`. Never hand `record.data` straight to a response.

## Engine, session and lifespan (`db.py`)

- `make_engine(url)`: every `sqlite` URL gets `connect_args={"check_same_thread": False}`
  (FastAPI runs sync dependencies and endpoints on different threadpool threads, and
  `TestClient` has threads of its own); databases named `None`, `""` or `":memory:"` also get
  `StaticPool` so every session shares the same in-memory database. Other URLs are passed through.
- `get_session(request)` yields a `Session` bound to `request.app.state.engine`, so nothing is
  created at import time and tests get a fresh engine per app.
  `SessionDep = Annotated[Session, Depends(get_session)]` is what routes take.
- `lifespan` runs `SQLModel.metadata.create_all(app.state.engine)` then `yield`, then
  `engine.dispose()` — the dispose is what lets the same SQLite file be reopened by a second app.
  `db.py` imports `ShowRecord` at module level purely for its side effect (registering the table);
  a new table must be imported there too or `create_all` silently skips it.
- No migrations: a schema change means deleting the local `lightshow.db` (or a `tmp_path` file in
  tests). Nothing else creates tables.

## Routes (`api/admin_shows.py`)

- `APIRouter(prefix="/api/admin/shows", tags=["admin"])`; every handler takes
  `_admin: AdminDep` (`Annotated[str, Depends(require_admin)]`) and `session: SessionDep`. Handlers
  are plain `def` — they block on the database, so they belong in FastAPI's threadpool.
- `GET /` → `list[ShowSummary]` sorted by `name`, each with `id`, `name`, `bpm`, `blocks`,
  `duration_ms`, `updated_at`; the summary compiles the show, so a stored row that no longer
  compiles fails the whole list with 422.
- `POST /` → 201 `ShowOut` (`{"id": int, "show": Show}`); `GET /{show_id}` → `ShowOut`;
  `PUT /{show_id}` → `ShowOut` (a full replace; the name may change, the id does not, and
  `updated_at` is refreshed); `DELETE /{show_id}` → 204; `GET /{show_id}/timeline` → `Timeline`.
- Errors: `_load` → 404 `{"detail": "show not found"}`; `_ensure_free_name` → 409
  `a show named 'x' already exists` (checked in code, allowing a rename onto the show's own name;
  the unique index is only the backstop); `_compile` turns the compiler's `ValueError` into 422.
- Compile *before* committing: a bad layout is rejected on POST and on PUT, and a failed PUT must
  leave the stored show untouched. Order is `_load` (PUT only) → `_compile` → `_ensure_free_name`
  → mutate → `commit()` → `refresh()`.
- `DELETE` returns an explicit `Response(status_code=204)` so no body is written.
- `create_app` includes this router before the static mounts, and admin auth rules (cookie only,
  same 401 body) are the `lightshow-admin-auth` skill's business. A new route in this module needs
  the same per-route `AdminDep` and a line in the parametrised 401 test.

## Tests (`tests/test_admin_shows.py`)

- `admin_client(settings)` is a contextmanager yielding `with TestClient(create_app(settings)) as
  client:` and presetting the session cookie — the `with` block is required, since only the
  lifespan creates the tables.
- Settings: `database_url="sqlite://"` (shared in-memory), `admin_password_hash` from a
  module-scoped fixture (keeps argon2 cheap) and a 32-char `secret_key`. Paths have a trailing
  slash on the collection route: `/api/admin/shows/`.
- Assertions compare against `Show.model_validate(payload).model_dump(mode="json")` and
  `compile_show(show)`, not hand-written JSON; `datetime.fromisoformat(summary["updated_at"])`
  must stay tzinfo-free.
- "Shows survive a restart" reuses one `sqlite:///{tmp_path / ...}` settings object across two
  `admin_client` blocks — that is the test that catches a missing `dispose()` or `create_all`.
