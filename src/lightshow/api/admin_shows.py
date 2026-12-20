"""Admin show routes: list, create, read, update, delete and compile a show.

Every route requires the admin session cookie. The handlers are plain ``def``: they block on the
database, which belongs in FastAPI's threadpool.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlmodel import Session, select

from lightshow.auth import require_admin
from lightshow.db import SessionDep
from lightshow.shows import Show, ShowRecord, Timeline, compile_show, show_of, utc_now

router = APIRouter(prefix="/api/admin/shows", tags=["admin"])

AdminDep = Annotated[str, Depends(require_admin)]


class ShowSummary(BaseModel):
    """One row of the show list: enough for the admin page, without the blocks."""

    id: int
    name: str
    bpm: float
    blocks: int
    duration_ms: int
    updated_at: datetime


class ShowOut(BaseModel):
    """A stored show with its id."""

    id: int
    show: Show


def _load(session: Session, show_id: int) -> ShowRecord:
    record = session.get(ShowRecord, show_id)
    if record is None:
        raise HTTPException(status_code=404, detail="show not found")
    return record


def _compile(show: Show) -> Timeline:
    """Compile ``show``, turning a bad layout into a validation error instead of a crash."""
    try:
        return compile_show(show)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _ensure_free_name(session: Session, name: str, show_id: int | None = None) -> None:
    """Refuse a name another stored show already uses; renaming a show to its own name is fine."""
    existing = session.exec(select(ShowRecord).where(ShowRecord.name == name)).first()
    if existing is not None and existing.id != show_id:
        raise HTTPException(status_code=409, detail=f"a show named {name!r} already exists")


def _out(record: ShowRecord) -> ShowOut:
    assert record.id is not None  # every stored row has an id
    return ShowOut(id=record.id, show=show_of(record))


def _summary(record: ShowRecord) -> ShowSummary:
    assert record.id is not None  # every stored row has an id
    show = show_of(record)
    return ShowSummary(
        id=record.id,
        name=show.name,
        bpm=show.bpm,
        blocks=len(show.blocks),
        duration_ms=_compile(show).duration_ms,
        updated_at=record.updated_at,
    )


@router.get("/")
def list_shows(session: SessionDep, _admin: AdminDep) -> list[ShowSummary]:
    """All shows, sorted by name."""
    records = session.exec(select(ShowRecord).order_by(ShowRecord.name)).all()
    return [_summary(record) for record in records]


@router.post("/", status_code=status.HTTP_201_CREATED)
def create_show(show: Show, session: SessionDep, _admin: AdminDep) -> ShowOut:
    """Store a new show, compiling it first so a bad layout is never saved."""
    _compile(show)
    _ensure_free_name(session, show.name)
    record = ShowRecord(name=show.name, data=show.model_dump(mode="json"))
    session.add(record)
    session.commit()
    session.refresh(record)
    return _out(record)


@router.get("/{show_id}")
def get_show(show_id: int, session: SessionDep, _admin: AdminDep) -> ShowOut:
    """One show, or 404."""
    return _out(_load(session, show_id))


@router.put("/{show_id}")
def update_show(show_id: int, show: Show, session: SessionDep, _admin: AdminDep) -> ShowOut:
    """Replace a show; the name may change, the id does not."""
    record = _load(session, show_id)
    _compile(show)
    _ensure_free_name(session, show.name, show_id=show_id)
    record.name = show.name
    record.data = show.model_dump(mode="json")
    record.updated_at = utc_now()
    session.add(record)
    session.commit()
    session.refresh(record)
    return _out(record)


@router.delete("/{show_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_show(show_id: int, session: SessionDep, _admin: AdminDep) -> Response:
    """Delete a show; 404 when it is not there."""
    record = _load(session, show_id)
    session.delete(record)
    session.commit()
    # An explicit empty response, so no body is written for a 204.
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{show_id}/timeline")
def show_timeline(show_id: int, session: SessionDep, _admin: AdminDep) -> Timeline:
    """The compiled cue timeline of a stored show."""
    return _compile(show_of(_load(session, show_id)))
