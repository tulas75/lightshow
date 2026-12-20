---
title: Clock sync maths
tags: [live, clock, sync, ntp, maths]
module: lightshow.live.clock
ticket_id: DEVO-8
updated_at: '2026-12-20'
---
# Clock sync maths

NTP-style estimation of the offset between a phone's clock and the server's clock. Pure Python, no
I/O: the module never touches a socket, a database or a request. The WebSocket that feeds it the
timestamps is on [Fan WebSocket, hub and clock sync](lightshow.live.md).

Everything here is re-exported by `lightshow/live/__init__.py` (`ClockEstimate`, `Sample`,
`estimate_offset`, `server_now_ms`), which is what the API and the tests import.

## `server_now_ms()`

```python
def server_now_ms() -> int:
    return time.time_ns() // 1_000_000
```

Milliseconds since the Unix epoch as an `int`. It is the **only** time source of the live code.

Pitfalls:

- Call it through the module — `from lightshow.live import clock` then `clock.server_now_ms()`.
  A `from lightshow.live import server_now_ms` binds the function object once, so a test's
  `monkeypatch.setattr(clock, "server_now_ms", ...)` silently misses and the test measures real
  time.
- New live code that needs a clock must go through this function (or through a value already
  derived from it); calling `time.time()` directly makes the timing tests flaky.

## `Sample`

A frozen dataclass of the four timestamps of one exchange, all in milliseconds:

| Field | Meaning |
|---|---|
| `t0` | Phone sends the ping. |
| `t1` | Server receives it. |
| `t2` | Server sends the pong. |
| `t3` | Phone receives the pong. |

Two derived properties:

- `offset_ms = ((t1 - t0) + (t2 - t3)) / 2` — how far the **server clock is ahead** of the
  phone's.
- `rtt_ms = (t3 - t0) - (t2 - t1)` — the round trip, with the server's own processing time
  (`t2 - t1`) removed.

```python
from lightshow.live import Sample

# Server clock 1000 ms ahead of the phone, 10 ms of delay each way, no processing time.
sample = Sample(t0=10_000, t1=11_010, t2=11_010, t3=10_020)
sample.offset_ms  # 1000.0
sample.rtt_ms  # 20.0
```

A symmetric delay is what makes the two-way average exact; an asymmetric path biases `offset_ms` by
half the asymmetry, which is why the lowest-RTT sample is preferred over an average.

## `estimate_offset(samples)`

Takes any `Iterable[Sample]` (generators included — it is consumed once) and returns a
`ClockEstimate(offset_ms, rtt_ms, samples)`:

1. Drop every sample whose `rtt_ms` is negative (a phone clock that stepped, or a `t3` that
   arrived before `t0`); not an error per sample.
2. Pick the survivor with the **lowest `rtt_ms`** — `min`, so on an exact tie the first one wins.
3. `samples` is the number of **usable** samples considered, not `len(input)`.
4. Raise `ValueError("no usable clock samples")` when nothing usable is left — an empty input and
   an all-negative-RTT input fail the same way, so callers handle one case.

```python
from lightshow.live import estimate_offset

estimate = estimate_offset(samples)  # ClockEstimate(offset_ms=50.0, rtt_ms=20.0, samples=3)
```

## Related

- [Fan WebSocket, hub and clock sync](lightshow.live.md) — the ping/pong that produces `Sample`s.
- [Fan player](lightshow.static.fan.md) — `estimateOffset`, the JS twin of `estimate_offset`.
- [How the show works](../architecture.md) — why the phones need the server clock at all.
- [Wiki index](../index.md)
