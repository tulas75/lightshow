---
title: Fan WebSocket, hub, clock sync and live show control
tags: [live, websocket, clock, sync, hub, admin, fastapi, control]
module: lightshow.live
ticket_id: DEVO-8
updated_at: '2026-12-20'
---
# Fan WebSocket, hub, clock sync and live show control

How a phone gets the server's clock, the current show state and the start signal: a public
WebSocket that answers NTP-style pings and pushes state snapshots, an in-memory registry of
connected fans, one in-memory `LiveShow` per app, and the admin routes that drive it. The maths
behind the timestamps is on [Clock sync maths](lightshow.live.clock.md).

| File | Role |
|---|---|
| `lightshow.live.clock` | `server_now_ms`, `Sample`, `ClockEstimate`, `estimate_offset` — pure, no I/O. |
| `lightshow.live.hub` | `FanSocket` protocol and `FanHub`: the connected sockets and `broadcast`. |
| `lightshow.live.control` | `LiveShow`: the one active show, its `t0` and the derived state. |
| `lightshow.live.__init__` | Re-exports `ClockEstimate`, `FanHub`, `LiveShow`, `Sample`, `estimate_offset`, `server_now_ms` via `__all__`. |
| `lightshow.api.fan` | The public WebSocket `WS /ws/fan` and `GET /api/live/state`. |
| `lightshow.api.admin_live` | The admin fan count and arm/start/stop/disarm. |

`create_app` builds one `FanHub` per app at `app.state.fan_hub` and one `LiveShow` at
`app.state.live`; the routes read them from `websocket.app.state` / `request.app.state`. Both
routers are included **before** the `/` static mounts — a later include would be swallowed by the
catch-all fan page. Like every other piece of live state the hub and the show are **per process**:
a restart drops all fans and the armed show, and a second worker would have its own set, its own
count and its own show.

## Routes

| Route | Auth | Response |
|---|---|---|
| `WS /ws/fan` | none (public) | One state snapshot on connect, then ping/pong; also receives the `state`/`stop` broadcasts pushed by the admin routes. See the protocol below. |
| `GET /api/live/state` | none (public) | The current snapshot, so a fan can catch up without the socket. |
| `GET /api/admin/live/fans` | `_admin: AdminDep` (session cookie) | `{"connected": 2}` — 401 `"not authenticated"` without it. |
| `POST /api/admin/live/arm` | admin | Body `{"show_id": 3}` → the armed snapshot. |
| `POST /api/admin/live/start` | admin | Body `{"lead_ms": 3000}` (or no body at all, same default) → `{"t0": 1003000, "server_now": 1000000}`. |
| `POST /api/admin/live/stop` | admin | The snapshot with `t0` cleared; never 409. |
| `POST /api/admin/live/disarm` | admin | The idle snapshot. |

`api/fan.py` is `APIRouter(tags=["fan"])`; `api/admin_live.py` is
`APIRouter(prefix="/api/admin/live", tags=["admin"])` and uses the same
`AdminDep = Annotated[str, Depends(require_admin)]` as the other admin routes — see
[Admin authentication](lightshow.auth.md).

## Wire protocol (`WS /ws/fan`)

Right after `accept()` and `hub.register()` the server sends one state frame, so a fan opening the
page mid-show catches up without asking:

```json
{"type": "state", "state": "armed", "show_name": "demo", "timeline": {...}, "t0": null}
```

Server → fan frames are always JSON objects with a `type`:

| `type` | When | Payload |
|---|---|---|
| `state` | On connect, and on every admin arm/start/stop/disarm | `state`, `show_name`, `timeline`, `t0` (see `LiveShow.snapshot()` below). |
| `stop` | `POST /api/admin/live/stop`, sent **before** the post-stop snapshot | Only `{"type": "stop"}` — a phone aborts playback immediately; the snapshot that follows says what is still armed. |
| `pong` | Answer to a `ping` | `t0` echoed, `t1`, `t2`. |
| `error` | Bad input | `detail`. |

After the connect frame, a phone sends one text frame per ping, with its own clock in milliseconds:

```json
{"type": "ping", "t0": 10000}
```

The server answers:

```json
{"type": "pong", "t0": 10000, "t1": 11002, "t2": 11003}
```

- `t0` is echoed back **unchanged** (a float stays a float); `t1` is the server time when the frame
  arrived, `t2` the server time just before the pong was sent. Together with the phone's `t3` that
  is one [`Sample`](lightshow.live.clock.md#sample) — the phone runs `estimate_offset` itself.
- Round trips are small because `t1` is stamped **immediately** after `receive_text()`, before any
  parsing, and `t2` is taken last, after the reply is built. Keep both stamps adjacent to the
  receive and the send.

Bad input never closes the socket: the server replies with
`{"type": "error", "detail": "..."}` and keeps looping on the same connection. The checks run in
this order, so the first one that fails decides the message:

| Input | `detail` |
|---|---|
| Not JSON at all (`not json`, `{`) | `invalid json` |
| Valid JSON that is not an object (`[1, 2]`, `"hello"`, `3`) | `expected a JSON object` |
| Missing, non-string or unknown `type` (`{}`, `{"type": "pong"}`, `{"type": 7}`) | `unknown message type` |
| `ping` without a numeric `t0` (`"soon"`, `null`, `true`) | `ping needs a numeric t0` |

`bool` is an `int` in Python, so `t0: true` is rejected explicitly before the `int`/`float` check.
Binary frames are out of scope — the loop only reads text.

Connection handling: `accept()`, `hub.register(websocket)`, loop, and `hub.unregister(websocket)` in
a `finally`. Only `WebSocketDisconnect` is caught; the `finally` is what keeps the admin count
right after a phone drops.

## `FanHub` (`live/hub.py`)

- `FanSocket` is a `Protocol` with the single method `async def send_text(self, data: str) -> None`.
  Starlette's `WebSocket` satisfies it structurally, so the route passes the real socket and tests
  pass a stub with no casts.
- The sockets live in a `set`: `register` is idempotent, `unregister` uses `discard` (safe twice —
  the WebSocket's `finally` relies on it), `count` is a property.
- `await broadcast(message)` dumps `message` to JSON once and sends it to every socket:

  ```python
  await hub.broadcast({"type": "start", "start_at": 1_234})
  ```

  It iterates a `list(self._sockets)` snapshot (sockets get dropped while iterating) and wraps each
  send in `try/except Exception`, discarding a socket that fails. A failure is never re-raised: one
  dead phone must not stop the broadcast to the rest. `send_text` rather than `send_json` keeps the
  stub surface to one method.

  The admin control routes and the fan WebSocket's connect frame are the callers.

## `LiveShow` (`live/control.py`)

The one active show of this process. A plain class with no HTTP knowledge: it stores
`show_id: int | None`, `timeline: Timeline | None` and `t0_ms: int | None` (all `None` while idle)
and never stores the show name — it comes from `timeline.show_name`.

The state is **derived**, never kept as a field:

| `state_at(now_ms)` | Condition |
|---|---|
| `idle` | `show_id is None or timeline is None` — checked **before** anything reads the clock. |
| `armed` | `t0_ms is None`, or `now_ms >= t0_ms + timeline.duration_ms` (finished, `t0` stays set). |
| `starting` | `now_ms < t0_ms`. |
| `running` | anything else. |

`state` is the same at `clock.server_now_ms()` (it returns `idle` without reading the clock), and
`snapshot()` is the one message fans and the admin page see:

```python
{
    "type": "state",
    "state": "starting",
    "show_name": "demo",
    "timeline": {...},  # Timeline.model_dump(mode="json"), or None while idle
    "t0": 1003000,
}
```

`t0` is reported verbatim — an armed show that already finished still reports its old `t0`. The
mutators are tiny and hold no 409 logic: `arm(show_id, timeline)` (clears `t0_ms`), `start(t0_ms)`,
`stop()` (`t0_ms = None`, the show stays armed), `disarm()` (all `None`).

## Admin control (`api/admin_live.py`)

Every route is `async def` (they `await hub.broadcast`) and guarded by `_admin: AdminDep`. They arm
a stored show, schedule its start and stop it; each one broadcasts the new snapshot and returns it.

| Route | Refusals | Notes |
|---|---|---|
| `POST /arm` | 409 `"show is starting or running"` (checked first), 404 `"show not found"`, 422 on a compile `ValueError` | Compiles the show like `admin_shows._compile`, then `live.arm(...)`. |
| `POST /start` | 409 `"no show armed"` unless `state_at(now)` is `armed` | `lead_ms` is 1000–10000 (default 3000), out of range is a FastAPI 422; the body itself is optional (no body = the default). The clock is read **once** and that same `now` feeds the guard and `t0 = now + lead_ms` → `{"t0": t0, "server_now": now}`. |
| `POST /stop` | never | Broadcasts `{"type": "stop"}` and then the snapshot. |
| `POST /disarm` | 409 `"show is starting or running"` | Broadcasts the idle snapshot. |

Only `armed` may start, so a finished show (`state_at` → `armed`, `t0` still set) can simply be
started again. A rejected `lead_ms` is a validation 422 raised before the handler runs, so the
armed show keeps its old `t0` (or `None`). The admin handlers run in the event loop, so `SessionDep`
is fine for the single read in `/arm` (FastAPI runs the sync dependency in its threadpool).

## Changing this module

- Add a new fan message type in `_reply(text, received_at)` in `api/fan.py`: it is a pure function
  that must never raise, and every rejection is an `{"type": "error", ...}` dict. Keep the existing
  details verbatim; the tests assert them.
- New public names go in `live/__init__.py`'s `__all__` as well as in their own module — the API
  and the tests import from `lightshow.live`.
- Use `clock.server_now_ms()` (module attribute), never a bound import of `server_now_ms`, or the
  tests cannot pin the clock.
- A new admin route needs its own `_admin: AdminDep`, since `require_admin` is per route.

## Tests

- `tests/test_clock.py` — the maths: epoch conversion (patching `clock.time.time_ns`), offset and
  RTT for symmetric and processing-time samples, lowest-RTT selection, dropping negative-RTT
  samples, generator input, and the `ValueError` cases.
- `tests/test_ws_fan.py` — the wire JSON. `fake_clock(monkeypatch, *times)` swaps
  `clock.server_now_ms` for a scripted clock that returns the given times in order and then repeats
  the last; every received frame consumes one stamp for `t1` and every answered ping one more for
  `t2`, so a bad message followed by a good ping needs three times. The idle state frame sent on
  connect reads no clock and is consumed first. The hub tests are plain `async def` and drive
  `FanHub` with a recording / failing `StubSocket`. The admin count is checked with a connected
  socket, after it closes, and for the 401 without the cookie.
- `tests/test_live_control.py` — the state machine and the routes. The `clk` fixture is a mutable
  clock (`clk.now = ...`) patched onto `lightshow.live.clock.server_now_ms`, so a test can move
  time across `starting` → `running` → finished without scripting reads. Shows are created through
  `POST /api/admin/shows/` and the duration is computed from the BPM grid.

## Related

- [Clock sync maths](lightshow.live.clock.md) — `Sample`, `ClockEstimate`, `estimate_offset`.
- [Fan player](lightshow.static.fan.md) — the client that sends the pings and plays the timeline.
- [Admin authentication](lightshow.auth.md) — the cookie and `require_admin`.
- [How the show works](../architecture.md) — where clock sync sits in the show flow.
- [Wiki index](../index.md)
