---
title: Database and show storage
tags: [database, sqlite, sqlmodel, storage, lifespan, session, shows]
module: lightshow.db
ticket_id: DEVO-5
updated_at: '2026-12-20'
---
# Database and show storage

Shows are persisted in SQLite, one row per show, through SQLModel. Three pieces do it:

| File | Role |
|---|---|
| `lightshow.shows.store` | The `shows` table and two helpers. Opens **no** connection. |
| `lightshow.db` | Engine (`make_engine`), the `get_session` dependency and the `lifespan`. |
| `lightshow.api.admin_shows` | The HTTP surface; see [the admin show API](lightshow.api.admin_shows.md). |

## Setting

| Setting | Default | Meaning |
|---|---|---|
| `database_url` | `"sqlite:///./lightshow.db"` | SQLAlchemy URL, read once in `create_app`. |

The engine lives on `app.state.engine`, so nothing is created at import time and every test app
gets its own database. In tests use `database_url="sqlite://"` (in-memory) or a `tmp_path` file.

## Table: `ShowRecord` (`shows/store.py`)

- `id` — primary key; `name` — `index=True, unique=True`; `data` — a JSON column holding
  `Show.model_dump(mode="json")`; `created_at`, `updated_at`.
- `data` is declared with `sa_column=Column(JSON, nullable=False)`. A `sa_column` cannot be
  combined with other sqlmodel column kwargs, which is why `data` has **no** Python default.
- The timestamps are annotated `pydantic.NaiveDatetime`, not `datetime`: sqlmodel 0.0.51 maps plain
  `datetime` to a timezone-aware column that *rejects* naive values on insert. `utc_now()` returns
  naive UTC (`datetime.now(UTC).replace(tzinfo=None)`) because SQLite drops `tzinfo` — the pair is
  what makes the round-trip exact. Keep both in step.
- `updated_at` has a `default_factory` but **no** `onupdate`; the PUT handler sets it explicitly.
- `show_of(record) -> Show` is `Show.model_validate(record.data)`. Writes store
  `show.model_dump(mode="json")`. Never hand `record.data` straight to a response.
- `__tablename__` carries `# pyright: ignore[reportAssignmentType]` (SQLAlchemy's `declared_attr`).

```python
from lightshow.shows import ShowRecord, show_of, utc_now

record = ShowRecord(name=show.name, data=show.model_dump(mode="json"))
session.add(record)
session.commit()
session.refresh(record)          # fills in id
show_again = show_of(record)     # a validated Show
```

## Engine, session, lifespan (`db.py`)

- `make_engine(database_url) -> Engine`: every `sqlite` URL gets
  `connect_args={"check_same_thread": False}` — FastAPI runs sync dependencies and sync endpoints
  in different threadpool threads and `TestClient` has threads of its own. Databases named `None`,
  `""` or `":memory:"` (`sqlite://`, `sqlite:///:memory:`) additionally get `StaticPool`, so every
  session shares one database. Other URLs pass straight through.
- `get_session(request)` yields a `Session` bound to `request.app.state.engine`.
  `SessionDep = Annotated[Session, Depends(get_session)]` is what routes declare.
- `lifespan(app)` is an `@asynccontextmanager`: on startup `SQLModel.metadata.create_all(...)`,
  after `yield` `engine.dispose()`. The dispose releases the file so a second app can reopen it.

`db.py` imports `ShowRecord` at module level purely for the side effect of registering the table in
`SQLModel.metadata`; without it `create_all` sees no tables at all. A new table must be imported
there too.

There are **no migrations**. A schema change means deleting the local `lightshow.db` (or the
`tmp_path` file in tests) and rebuilding; nothing else creates tables.

## Pitfalls

- Tables exist only inside the `lifespan`, so tests must use
  `with TestClient(create_app(settings)) as client:` — a bare `TestClient(app)` never runs startup
  and every query fails with "no such table".
- Do not put `check_same_thread=True` back for file databases: the sync endpoints would raise
  "SQLite objects created in a thread can only be used in that same thread".
- In-memory URLs without `StaticPool` give each connection its own empty database, so a show
  created in one request disappears in the next.
- Timestamps stay naive UTC end to end. Adding tz-awareness breaks inserts, and tests assert
  `datetime.fromisoformat(summary["updated_at"]).tzinfo is None`.

## Related

- [Admin show API](lightshow.api.admin_shows.md) — the routes that read and write this table.
- [Show model and cue compiler](lightshow.shows.md) — the `Show` stored in `data`.
- [Wiki index](../index.md)
