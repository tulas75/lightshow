"""The database: engine setup, the session dependency and the app lifespan."""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

# Imported for its side effect: this registers the ``shows`` table in SQLModel.metadata,
# without which create_all() would see no tables at all.
from lightshow.shows.store import ShowRecord  # noqa: F401

_IN_MEMORY_DATABASES = (None, "", ":memory:")


def make_engine(database_url: str) -> Engine:
    """Build the engine for ``database_url``, tuned for SQLite and for FastAPI's threadpool."""
    url = make_url(database_url)
    kwargs: dict[str, Any] = {}
    if url.get_backend_name() == "sqlite":
        # FastAPI runs sync dependencies and sync endpoints in different threadpool threads, and
        # TestClient has threads of its own, so the connection must not be tied to one thread.
        kwargs["connect_args"] = {"check_same_thread": False}
        if url.database in _IN_MEMORY_DATABASES:
            # One shared connection, so every session sees the same in-memory database.
            kwargs["poolclass"] = StaticPool
    return create_engine(database_url, **kwargs)


def get_session(request: Request) -> Iterator[Session]:
    """Yield a session bound to the app's engine; closed when the request is done."""
    engine: Engine = request.app.state.engine
    with Session(engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create the tables on startup and release the database file on shutdown."""
    SQLModel.metadata.create_all(app.state.engine)
    yield
    app.state.engine.dispose()
