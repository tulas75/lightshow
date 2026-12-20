"""Shows: blocks on a BPM grid (on, off, pulse, strobe, ...) compiled into a cue timeline.

Pure Python with no I/O: the most heavily tested part of lightshow. ``store`` declares the SQLite
table a show is saved in, but opens no connection.
"""

from lightshow.shows.compiler import MIN_CUE_GAP_MS, compile_show
from lightshow.shows.model import (
    Block,
    Cue,
    Effect,
    OffEffect,
    OnEffect,
    PulseEffect,
    Show,
    StrobeEffect,
    Timeline,
)
from lightshow.shows.store import ShowRecord, show_of, utc_now

__all__ = [
    "MIN_CUE_GAP_MS",
    "Block",
    "Cue",
    "Effect",
    "OffEffect",
    "OnEffect",
    "PulseEffect",
    "Show",
    "ShowRecord",
    "StrobeEffect",
    "Timeline",
    "compile_show",
    "show_of",
    "utc_now",
]
