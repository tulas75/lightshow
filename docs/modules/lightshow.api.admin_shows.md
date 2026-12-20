---
title: Admin show API
tags: [admin, api, fastapi, crud, shows, timeline]
module: lightshow.api.admin_shows
ticket_id: DEVO-5
updated_at: '2026-12-20'
---
# Admin show API

The CRUD surface over the stored shows: list, create, read, replace, delete, and compile a show to
its timeline. Every route is behind `require_admin` (session cookie). Storage details — the table,
the engine, the session dependency — are on [Database and show storage](lightshow.db.md).

`router = APIRouter(prefix="/api/admin/shows", tags=["admin"])`, included by `create_app`
**before** the static mounts.

## Routes

All paths take a trailing slash only on the collection route.

| Route | Body | Response |
|---|---|---|
| `GET /api/admin/shows/` | — | 200 `list[ShowSummary]`, sorted by `name`. |
| `POST /api/admin/shows/` | `Show` | 201 `ShowOut`. |
| `GET /api/admin/shows/{show_id}` | — | 200 `ShowOut`. |
| `PUT /api/admin/shows/{show_id}` | `Show` | 200 `ShowOut`; a full replace, the name may change. |
| `DELETE /api/admin/shows/{show_id}` | — | 204, empty body. |
| `GET /api/admin/shows/{show_id}/timeline` | — | 200 `Timeline`. |

Response models:

- `ShowSummary`: `id`, `name`, `bpm`, `blocks` (count), `duration_ms`, `updated_at` — enough for the
  admin page without shipping every block. `duration_ms` comes from compiling the show.
- `ShowOut`: `{"id": int, "show": Show}` — the full stored show.

`GET /api/admin/shows/` answers (timestamps are naive UTC, no offset):

```json
[{"id": 1, "name": "opener", "bpm": 120.0, "blocks": 1, "duration_ms": 4000,
  "updated_at": "2026-12-20T10:11:12.345678"}]
```

## Errors

| Status | When | Body |
|---|---|---|
| 401 | No/invalid admin cookie | `{"detail": "not authenticated"}` |
| 404 | Unknown `show_id` | `{"detail": "show not found"}` |
| 409 | Another stored show already uses that name | `{"detail": "a show named 'opener' already exists"}` |
| 422 | Body fails `Show` validation, or the layout does not compile | Pydantic errors, or `{"detail": "overlapping blocks: ..."}` |

Validation and compilation both happen **before** the commit, so a rejected POST stores nothing and
a rejected PUT leaves the stored show untouched. `_compile` turns the compiler's `ValueError` into
a 422; `_ensure_free_name` allows a rename onto the show's own name, and the unique index on
`name` is only the backstop.

## Changing this module

- Handlers are plain `def`, not `async def`: they block on the database, which belongs in FastAPI's
  threadpool.
- Every handler takes `session: SessionDep` and `_admin: AdminDep`
  (`Annotated[str, Depends(require_admin)]`). `require_admin` is per route, not a router guard, so
  a new route needs its own dependency — and a line in the parametrised 401 test.
- Follow the order `_load` (PUT/DELETE/GET by id) → `_compile` → `_ensure_free_name` → mutate →
  `commit()` → `refresh()`. Skipping `refresh()` leaves `record.id` `None` on create.
- `DELETE` returns an explicit `Response(status_code=status.HTTP_204_NO_CONTENT)`; the decorator
  keeps `status_code=` for the OpenAPI schema, but without the explicit response FastAPI would
  write a body for a 204.
- `GET /` compiles every stored show to fill `duration_ms`, so a stored row that no longer compiles
  fails the **whole list** with 422 — the route reports it rather than hiding it.

## Tests (`tests/test_admin_shows.py`)

`admin_client(settings)` wraps `with TestClient(create_app(settings))` and presets the session
cookie; the `with` block is required because only the lifespan creates the tables. Tests use
`database_url="sqlite://"`, a module-scoped password hash (argon2 is slow) and assert against
`Show.model_validate(payload).model_dump(mode="json")` and `compile_show(show)` rather than
hand-written JSON. "Shows survive a restart" reuses one `tmp_path` file across two apps — that is
the test that catches a missing `create_all` or `dispose`.

## Related

- [Database and show storage](lightshow.db.md) — the `shows` table, engine and lifespan.
- [Admin authentication](lightshow.auth.md) — `require_admin`, the cookie and the login routes.
- [Show model and cue compiler](lightshow.shows.md) — what `Show` and `Timeline` look like.
- [Wiki index](../index.md)
