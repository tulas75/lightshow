"""Tests for the pure clock-sync maths and the server clock."""

import pytest

from lightshow.live import ClockEstimate, Sample, clock, estimate_offset


def _sample(offset: int, rtt: int) -> Sample:
    """A Sample with ``offset`` as the true clock offset and ``rtt`` as its round-trip time."""
    t0 = 1_000
    t3 = t0 + rtt
    t1 = t0 + offset + rtt // 2
    return Sample(t0=t0, t1=t1, t2=t1, t3=t3)


def test_server_now_ms_is_epoch_milliseconds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock.time, "time_ns", lambda: 1_700_000_000_123_456_789)

    assert clock.server_now_ms() == 1_700_000_000_123
    assert isinstance(clock.server_now_ms(), int)


def test_sample_with_a_symmetric_exchange() -> None:
    # The server clock is 1000 ms ahead of the phone, 10 ms of delay each way, no processing.
    sample = Sample(t0=10_000, t1=11_010, t2=11_010, t3=10_020)

    assert sample.offset_ms == 1000.0
    assert sample.rtt_ms == 20.0


def test_sample_with_processing_time() -> None:
    sample = Sample(t0=0, t1=5, t2=15, t3=28)

    assert sample.rtt_ms == 18.0
    assert sample.offset_ms == -4.0


def test_estimate_picks_the_lowest_rtt_sample() -> None:
    samples = [
        _sample(offset=10, rtt=100),
        _sample(offset=50, rtt=20),
        _sample(offset=90, rtt=60),
    ]

    assert estimate_offset(samples) == ClockEstimate(offset_ms=50.0, rtt_ms=20.0, samples=3)


def test_estimate_drops_negative_rtt_samples() -> None:
    backwards = Sample(t0=1_000, t1=1_005, t2=1_005, t3=990)
    assert backwards.rtt_ms == -10.0

    estimate = estimate_offset([backwards, _sample(offset=7, rtt=30)])

    assert estimate == ClockEstimate(offset_ms=7.0, rtt_ms=30.0, samples=1)


def test_estimate_accepts_a_generator() -> None:
    estimate = estimate_offset(_sample(offset=3, rtt=8) for _ in range(2))

    assert estimate == ClockEstimate(offset_ms=3.0, rtt_ms=8.0, samples=2)


@pytest.mark.parametrize(
    "samples",
    [
        [],
        [Sample(t0=1_000, t1=1_005, t2=1_005, t3=990)],
        [
            Sample(t0=1_000, t1=1_005, t2=1_005, t3=990),
            Sample(t0=2_000, t1=2_001, t2=2_005, t3=1_990),
        ],
    ],
)
def test_estimate_without_a_usable_sample_raises(samples: list[Sample]) -> None:
    with pytest.raises(ValueError):
        estimate_offset(samples)
