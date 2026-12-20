"""Clock sync maths for the fan WebSocket: NTP-style offset and round-trip estimation.

Pure Python, no I/O. :func:`server_now_ms` is the only time source of the live code, so tests can
monkeypatch ``lightshow.live.clock.server_now_ms`` to pin the server clock.
"""

import time
from collections.abc import Iterable
from dataclasses import dataclass


def server_now_ms() -> int:
    """The server clock: milliseconds since the Unix epoch.

    This is the only time source of the live code; call it through the module
    (``clock.server_now_ms()``) so a test can monkeypatch it.
    """
    return time.time_ns() // 1_000_000


@dataclass(frozen=True)
class Sample:
    """One ping/pong exchange, all times in milliseconds.

    ``t0`` is when the phone sent the ping, ``t1`` when the server received it, ``t2`` when the
    server answered and ``t3`` when the phone received the answer.
    """

    t0: int
    t1: int
    t2: int
    t3: int

    @property
    def offset_ms(self) -> float:
        """How far the server clock is ahead of the phone's clock, in milliseconds."""
        return ((self.t1 - self.t0) + (self.t2 - self.t3)) / 2

    @property
    def rtt_ms(self) -> float:
        """The round-trip time of the exchange, in milliseconds."""
        return (self.t3 - self.t0) - (self.t2 - self.t1)


@dataclass(frozen=True)
class ClockEstimate:
    """The offset and round-trip time of the best sample, and how many samples were usable."""

    offset_ms: float
    rtt_ms: float
    samples: int


def estimate_offset(samples: Iterable[Sample]) -> ClockEstimate:
    """Pick the lowest-RTT sample and report its offset.

    Samples with a negative round-trip time are dropped. ``ClockEstimate.samples`` is the number
    of usable (non-negative RTT) samples considered. Raises :class:`ValueError` when no usable
    sample is left.
    """
    usable = [sample for sample in samples if sample.rtt_ms >= 0]
    if not usable:
        raise ValueError("no usable clock samples")
    best = min(usable, key=lambda sample: sample.rtt_ms)
    return ClockEstimate(offset_ms=best.offset_ms, rtt_ms=best.rtt_ms, samples=len(usable))
