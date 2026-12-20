"""The stored form of a show: one SQLite row per show.

Only the table and two tiny helpers live here; nothing in this module opens a connection.
"""

from datetime import UTC, datetime
from typing import Any

from pydantic import NaiveDatetime
from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel

from lightshow.shows.model import Show


def utc_now() -> datetime:
    """Naive UTC timestamp: SQLite drops ``tzinfo``, so naive UTC round-trips exactly."""
    return datetime.now(UTC).replace(tzinfo=None)


class ShowRecord(SQLModel, table=True):
    """A show as stored: its name, the JSON dump of the show and the two timestamps."""

    __tablename__ = "shows"  # pyright: ignore[reportAssignmentType]

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    # A sa_column cannot be combined with other sqlmodel column kwargs, so no Python default.
    data: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    # NaiveDatetime keeps the columns naive (utc_now() is naive UTC), unlike plain ``datetime``
    # which SQLModel maps to a timezone-aware column that rejects naive values.
    created_at: NaiveDatetime = Field(default_factory=utc_now)
    updated_at: NaiveDatetime = Field(default_factory=utc_now)


def show_of(record: ShowRecord) -> Show:
    """Rebuild the validated show from a stored row."""
    return Show.model_validate(record.data)
