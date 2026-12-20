---
name: lightshow-fan-clock
description: Use when changing fan clock sync (the ping/pong WebSocket, offset/RTT maths in lightshow.live, the FanHub registry and broadcast), the public live-state endpoint, or the admin live routes (fan count, arm/start/stop/disarm).
metadata:
  tracked_globs: "src/lightshow/live/clock.py src/lightshow/live/hub.py src/lightshow/live/__init__.py src/lightshow/api/fan.py src/lightshow/api/admin_live.py tests/test_clock.py tests/test_ws_fan.py"
---
# Fan clock sync, hub and fan WebSocket

`live/clock.py` is pure maths, `live/hub.py` is the in-memory fan registry, `live/control.py` is
the live-show state machine (see the `lightshow-live-control` skill), `api/fan.py` is the public
fan surface and `api/admin_live.py` are the admin live routes. The app creates the hub as
`app.state.fan_hub` and the show control as `app.state.live`; routes read them from
`request.app.state` / `websocket.app.state`.

## Server clock and maths (`live/clock.py`)

- `server_now_ms()` is the single time source of the live code: `time.time_ns() // 1_000_000`, an
  `int`. Call it through the module (`clock.server_now_ms()`), never `from ... import
  server_now_ms`, or a test's `monkeypatch.setattr(clock, "server_now_ms", ...)` silently misses.
  Keeping the whole live code on this one function is what makes time deterministic in tests.
- `Sample(t0, t1, t2, t3)` (frozen, milliseconds): phone send, server receive, server answer,
  phone receive. `offset_ms = ((t1 - t0) + (t2 - t3)) / 2` — positive when the server clock is
  **ahead** of the phone; `rtt_ms = (t3 - t0) - (t2 - t1)`.
- `estimate_offset(samples)` takes any `Iterable[Sample]` (generators included), drops samples with
  a negative RTT, picks the **lowest-RTT** survivor and returns
  `ClockEstimate(offset_ms, rtt_ms, samples)` where `samples` counts the *usable* samples, not the
  input length. Raises `ValueError("no usable clock samples")` when nothing usable is left.
- `live/__init__.py` re-exports `ClockEstimate`, `FanHub`, `LiveShow`, `Sample`, `estimate_offset`,
  `server_now_ms` via `__all__`; add new public names there, and import the `clock` submodule
  (`from lightshow.live import clock`) when you need to monkeypatch it. `LiveShow` calls its clock
  the same way, so one `monkeypatch.setattr(clock, "server_now_ms", ...)` pins both.

## Hub (`live/hub.py`)

- `FanSocket` is a `Protocol` with only `async def send_text(self, data: str) -> None`; Starlette's
  `WebSocket` satisfies it structurally, and tests use a `StubSocket` that records or raises.
- `FanHub` keeps a `set` of sockets: `register` is idempotent, `unregister` is `discard` (safe to
  call twice, which the `finally` in the WebSocket relies on), `count` is a property.
- `broadcast(message)` dumps JSON once, iterates a `list(self._sockets)` snapshot, and catches
  `Exception` per socket, discarding the failures: one dead phone must never stop a broadcast, and
  mutating the set during iteration must not blow up.

## Public fan surface (`api/fan.py`)

- `GET /api/live/state` → `live.snapshot()`: the same JSON the WebSocket sends on connect, so a fan
  that cannot open a socket can catch up. No auth, no broadcast.
- `@router.websocket("/ws/fan")`: `accept()`, `hub.register(websocket)`, then send
  `json.dumps(live.snapshot())` as the **first frame** (a late joiner catches up), loop on
  `receive_text()`, stamp `t1` **immediately** after receive (before any parsing), send the reply,
  and `hub.unregister(websocket)` in `finally`. Catch `WebSocketDisconnect` only.
- Pong: `{"type": "pong", "t0": <echoed unchanged>, "t1": <receive ms>, "t2": <send ms>}`. `t2` is
  taken last, just before returning, so it is the server time just before sending. `t0` is echoed
  as sent — floats must come back unchanged, so never coerce it to `int`.
- `_reply(text, received_at)` is pure and never raises: bad input becomes
  `{"type": "error", "detail": ...}` and the socket stays open. Exact details, in this order:
  `invalid json`, `expected a JSON object`, `unknown message type`, `ping needs a numeric t0`.
  `bool` is an `int` in Python, so reject `isinstance(t0, bool)` before the `(int, float)` check.

## Admin live routes (`api/admin_live.py`)

`APIRouter(prefix="/api/admin/live", tags=["admin"])`, every route guarded with `_admin: AdminDep`
(`Annotated[str, Depends(require_admin)]`) — same cookie rules as the other admin routes, see
`lightshow-admin-auth`. The state-changing routes are `async` (they await the broadcast), push the
new snapshot to every fan and return it to the caller (except `/start`, which returns
`{"t0", "server_now"}`). The refusals live here, never in `LiveShow`:

- `GET /fans` → `{"connected": hub.count}`.
- `POST /arm` `{"show_id": int}`: 409 `"show is starting or running"` first (before any DB read),
  then `session.get(ShowRecord, id)` → 404 `"show not found"`, then
  `compile_show(show_of(record))` whose `ValueError` becomes 422. Re-arming replaces the armed show
  and clears `t0`.
- `POST /start` `{"lead_ms": int}` (`StartRequest`, `ge=1000`, `le=10_000`, default 3000; the body
  is optional, `{}` and no body both use the default). Reads `clock.server_now_ms()` **once**,
  requires `live.state_at(now) == "armed"` → otherwise 409 `"no show armed"` (a finished show is
  `armed` again, so it can be restarted), then `live.start(now + lead_ms)` and returns
  `{"t0", "server_now"}` instead of a snapshot. Reading the clock twice would desync `t0`.
- `POST /stop`: never 409. `live.stop()`, broadcast `{"type": "stop"}` **then** the snapshot, so
  fans kill the lights before they hear the new state. The show stays armed for another start.
- `POST /disarm`: 409 `"show is starting or running"` while starting/running, otherwise drops the
  show and returns the idle snapshot.

## Tests (`tests/test_clock.py`, `tests/test_ws_fan.py`)

- `test_clock.py` pins the epoch conversion by patching `clock.time.time_ns`, and asserts the
  result is an `int`; the `estimate_offset` error cases are parametrised over `[]` and
  all-negative-RTT inputs.
- `test_ws_fan.py` builds settings with `database_url="sqlite://"`, a module-scoped
  `hash_password` fixture and a 32-char `secret_key`, and presets the session cookie for the admin
  `client` fixture (`anonymous_client` for the 401 check).
- `fake_clock(monkeypatch, *times)` replaces `clock.server_now_ms` with a `ScriptedClock` that
  returns the times in order and then repeats the last one. Every received message consumes one
  stamp (`t1` of the ping) and every answered ping one more (`t2`), so a bad message followed by a
  ping needs three times. The state frame sent on connect consumes a stamp **only** when a show is
  armed or running (an idle snapshot never reads the clock), so these websocket tests start from
  the idle app and count two stamps. `_reply` is only reached through the socket, so assert the
  wire JSON.
- Hub tests are plain `async def` (no marker — `asyncio_mode = "auto"`) and drive `FanHub` with
  `StubSocket`, including the failing socket and the double `unregister`. The tests that drive
  arm/start/stop/disarm and their broadcasts live in `tests/test_live_control.py` (see the
  `lightshow-live-control` skill).
