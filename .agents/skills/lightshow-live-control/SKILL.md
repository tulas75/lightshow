---
name: lightshow-live-control
description: Use when changing lightshow.live.control (the LiveShow arm/start/stop state machine) or tests/test_live_control.py, which also covers the admin arm/start/stop/disarm routes and their broadcasts.
metadata:
  tracked_globs: "src/lightshow/live/control.py tests/test_live_control.py"
---
# Live show state machine (`live/control.py`)

`LiveShow` is a plain class with no HTTP knowledge: `create_app` makes one per process as
`app.state.live`, routes read it from `request.app.state.live`. The state is in memory only, so a
restart drops the armed show. Everything about which requests are refused (409/404/422) belongs to
`api/admin_live.py` — see the `lightshow-fan-clock` skill; the mutators here are unconditional.

## Fields and state

- `show_id`, `timeline`, `t0_ms` — all `None` while idle. The show name is never stored: it is
  read from `timeline.show_name` when building the snapshot, so arming a renamed show cannot drift.
- The state is derived, never kept as a field: a cached state would go stale as the clock moves.
- `state_at(now_ms)` is pure and checks in this order: no show → `idle`; `t0_ms is None` → `armed`;
  `now_ms >= t0_ms + timeline.duration_ms` → `armed` (finished, and `t0` is **kept** so
  `POST /start` can simply restart it); `now_ms < t0_ms` → `starting`; else `running`. Boundaries:
  exactly `t0` is already `running`, exactly `t0 + duration` is finished.
- `state` is the property the routes and the snapshot use; it returns `idle` **without reading the
  clock** (tests assert that with a clock that raises) and otherwise calls
  `state_at(clock.server_now_ms())` through the module, never a bound import.

## Snapshot

`snapshot()` is the wire message and the single source of what fans see:
`{"type": "state", "state", "show_name", "timeline", "t0"}`. `timeline` is
`model_dump(mode="json")` (or `None`), `t0` is reported verbatim (no "is it finished?" rewriting),
and everything but `type`/`state` is `None` when idle. Both the WebSocket connect frame, the
`GET /api/live/state` route and every admin broadcast use it — do not build a second shape.

## Mutators

- `arm(show_id, timeline)` sets both and clears any previous `t0`.
- `start(t0_ms)` only stores `t0_ms`; callers compute `t0` from a single clock read.
- `stop()` clears `t0_ms` and keeps the show armed.
- `disarm()` clears all three fields.

## Tests (`tests/test_live_control.py`)

- Part one drives `LiveShow` directly with no app; part two uses the module-scoped `password_hash`
  fixture, a `client` with the session cookie preset and an `anonymous_client` for the 401 table
  over all four POST routes.
- `clk` is a `MutableClock` whose `now` the test sets — unlike the `ScriptedClock` in
  `tests/test_ws_fan.py`, and it also pins the clock for `/api/live/state` and the broadcasts, so
  set `clk.now` before each request whose state you assert.
- `IDLE_SNAPSHOT` is asserted by exact equality in many places: adding a key to `snapshot()`
  breaks them all at once. The compiled demo timeline is 4000 ms (2 bars at 120 bpm, 4/4).
- Broadcast order matters: `POST /stop` yields `{"type": "stop"}` first and then the armed
  snapshot, the other routes yield exactly one snapshot frame.
