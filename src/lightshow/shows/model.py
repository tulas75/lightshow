"""Show model: blocks on a BPM grid and the compiled cue timeline."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class OnEffect(BaseModel):
    """Light on for the whole block."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["on"] = "on"


class OffEffect(BaseModel):
    """Light off for the whole block."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["off"] = "off"


class PulseEffect(BaseModel):
    """On at the start of every beat, off again after ``duty`` of the beat."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["pulse"] = "pulse"
    duty: float = Field(default=0.5, ge=0.1, le=0.9)


class StrobeEffect(BaseModel):
    """Constant-rate flashing, independent of the beat."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["strobe"] = "strobe"
    rate_hz: float = Field(..., ge=1, le=5)


Effect = Annotated[
    OnEffect | OffEffect | PulseEffect | StrobeEffect,
    Field(discriminator="type"),
]


class Block(BaseModel):
    """A span of whole bars that plays one effect."""

    start_bar: int = Field(..., ge=1)
    bars: int = Field(..., ge=1)
    effect: Effect


class Show(BaseModel):
    """A show: a name, a tempo grid and a non-empty list of blocks."""

    name: str = Field(..., min_length=1)
    bpm: float = Field(..., ge=40, le=220)
    beats_per_bar: int = Field(default=4, ge=1, le=12)
    blocks: list[Block] = Field(..., min_length=1)


class Cue(BaseModel):
    """Switch the light to ``on`` (or off) at ``t_ms`` milliseconds after the start."""

    t_ms: int
    on: bool


class Timeline(BaseModel):
    """The compiled show: all cues plus the total duration in milliseconds."""

    show_name: str
    duration_ms: int
    cues: list[Cue]
