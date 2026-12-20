---
title: Fan WebSocket, hub and clock sync
tags: [live, websocket, clock, sync, hub, admin, fastapi]
module: lightshow.live
ticket_id: DEVO-6
updated_at: '2026-12-20'
---
# Fan WebSocket, hub and clock sync

How a phone gets the server's clock: a public WebSocket that answers NTP-style pings, an in-memory
registry of connected fans, and an admin count endpoint. The maths behind the timestamps is on
[Clock sync maths](lightshow.live.clock.md).

| File | Role |
|---|---|
| `lightshow.live.clock` | `server_now_ms`, `Sample`, `ClockEstimate`, `estimate_offset` — pure, no I/O. |
| `lightshow.live.hub` | `FanSocket` protocol and `FanHub`: the connected sockets and `broadcast`. |
| `lightshow.live.__init__` | Re-exports `ClockEstimate`, `FanHub`, `Sample`, `estimate_offset`, `server_now_ms` via `__all__`. |
| `lightshow.api.fan` | The public WebSocket `WS /ws/fan`. |
| `lightshow.api.admin_live` | The admin-only fan count. |

`create_app` builds one `FanHub` per app at `app.state.fan_hub`; the routes read it from
`websocket.app.state` / `request.app.state`. Both routers are included **before** the `/` static
mounts — a later include would be swallowed by the catch-all fan page. Like every other piece of
live state the hub is **per process**: a restart drops all fans, and a second worker would have its
own set and its own count.

## Routes

| Route | Auth | Response |
|---|---|---|
| `WS /ws/fan` | none (public) | Ping/pong JSON frames; see the protocol below. |
| `GET /api/admin/live/fans` | `_admin: AdminDep` (session cookie) | `{"connected": 2}` — 401 `"not authenticated"` without it. |

`api/fan.py` is `APIRouter(tags=["fan"])`; `api/admin_live.py` is
`APIRouter(prefix="/api/admin/live", tags=["admin"])` and uses the same
`AdminDep = Annotated[str, Depends(require_admin)]` as the other admin routes — see
[Admin authentication](lightshow.auth.md).

## Wire protocol (`WS /ws/fan`)

A phone sends one text frame per ping, with its own clock in milliseconds:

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

  No route calls `broadcast` yet — it is ready for the "the show starts at server time T0" message.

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
  `t2`, so a bad message followed by a good ping needs three times. The hub tests are plain
  `async def` and drive `FanHub` with a recording / failing `StubSocket`. The admin count is checked
  with a connected socket, after it closes, and for the 401 without the cookie.

## Related

- [Clock sync maths](lightshow.live.clock.md) — `Sample`, `ClockEstimate`, `estimate_offset`.
- [Admin authentication](lightshow.auth.md) — the cookie and `require_admin`.
- [How the show works](../architecture.md) — where clock sync sits in the show flow.
- [Wiki index](../index.md)
