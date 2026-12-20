---
name: lightshow-fan-clock
description: Use when changing fan clock sync (the ping/pong WebSocket, offset/RTT maths in lightshow.live, the FanHub registry and broadcast) or the admin connected-fan count.
metadata:
  tracked_globs: "src/lightshow/live/clock.py src/lightshow/live/hub.py src/lightshow/live/__init__.py src/lightshow/api/fan.py src/lightshow/api/admin_live.py tests/test_clock.py tests/test_ws_fan.py"
---
# Fan clock sync, hub and fan WebSocket

`live/clock.py` is pure maths, `live/hub.py` is the in-memory fan registry, `api/fan.py` is the
WebSocket, `api/admin_live.py` is the admin fan count. The app creates the hub as
`app.state.fan_hub`; routes read it from `request.app.state` / `websocket.app.state`.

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
- `live/__init__.py` re-exports `ClockEstimate`, `FanHub`, `Sample`, `estimate_offset`,
  `server_now_ms` via `__all__`; add new public names there, and import the `clock` submodule
  (`from lightshow.live import clock`) when you need to monkeypatch it.

## Hub (`live/hub.py`)

- `FanSocket` is a `Protocol` with only `async def send_text(self, data: str) -> None`; Starlette's
  `WebSocket` satisfies it structurally, and tests use a `StubSocket` that records or raises.
- `FanHub` keeps a `set` of sockets: `register` is idempotent, `unregister` is `discard` (safe to
  call twice, which the `finally` in the WebSocket relies on), `count` is a property.
- `broadcast(message)` dumps JSON once, iterates a `list(self._sockets)` snapshot, and catches
  `Exception` per socket, discarding the failures: one dead phone must never stop a broadcast, and
  mutating the set during iteration must not blow up.

## Fan WebSocket (`api/fan.py`)

- `@router.websocket("/ws/fan")`: `accept()`, `hub.register(websocket)`, loop on
  `receive_text()`, stamp `t1` **immediately** after receive (before any parsing), send the reply,
  and `hub.unregister(websocket)` in `finally`. Catch `WebSocketDisconnect` only.
- Pong: `{"type": "pong", "t0": <echoed unchanged>, "t1": <receive ms>, "t2": <send ms>}`. `t2` is
  taken last, just before returning, so it is the server time just before sending. `t0` is echoed
  as sent — floats must come back unchanged, so never coerce it to `int`.
- `_reply(text, received_at)` is pure and never raises: bad input becomes
  `{"type": "error", "detail": ...}` and the socket stays open. Exact details, in this order:
  `invalid json`, `expected a JSON object`, `unknown message type`, `ping needs a numeric t0`.
  `bool` is an `int` in Python, so reject `isinstance(t0, bool)` before the `(int, float)` check.

## Admin count (`api/admin_live.py`)

- `GET /api/admin/live/fans` → `{"connected": hub.count}`, `APIRouter(prefix="/api/admin/live",
  tags=["admin"])`, guarded per route with `_admin: AdminDep` (`Annotated[str,
  Depends(require_admin)]`). Same cookie rules as the other admin routes — see
  `lightshow-admin-auth`.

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
  ping needs three times. `_reply` is only reached through the socket, so assert the wire JSON.
- Hub tests are plain `async def` (no marker — `asyncio_mode = "auto"`) and drive `FanHub` with
  `StubSocket`, including the failing socket and the double `unregister`.
