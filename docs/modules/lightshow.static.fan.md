---
title: Fan player (torch / screen, clock-synced playback)
tags: [fan, player, static, javascript, torch, clock, sync, pwa]
module: lightshow.static.fan
ticket_id: DEVO-10
updated_at: '2026-12-20'
---
# Fan player (torch / screen, clock-synced playback)

The PWA a fan opens: one *Join* tap, then the phone becomes a light that plays the compiled
timeline on T0 against the server clock. Plain ES module in `src/lightshow/static/fan/`, **no build
step, no dependencies, no Node tooling**. `app.py` mounts the directory at `/` as the last static
mount, so the page links its own assets root-relative (`/player.js`, `/sw.js`,
`/manifest.webmanifest`) — keep that style for any new asset.

| File | Role |
|---|---|
| `index.html` | The shell: `#light` (screen fallback), status/mode lines, the Join button, the module script, the service-worker registration. |
| `player.js` | Everything else: exported pure helpers, Join, output mode, clock sync, render loop, reconnect. |
| `stand.js` | Decorative canvas: the stand of phones behind the page, with one wave of light when you join. Never touches the player. |
| `sw.js` | Versioned shell cache (`lightshow-shell-v4`), network-first with a cache fallback for `GET`. |
| `manifest.webmanifest` | `display: "fullscreen"`, `start_url: "/"`, night-blue theme. |

The server side it talks to — the `WS /ws/fan` frames, `LiveShow` states, the ping/pong format — is
on [Fan WebSocket, hub and live show control](lightshow.live.md); the offset maths on the Python
side is [Clock sync maths](lightshow.live.clock.md).

## Exported pure helpers (`player.js`)

The Python module is the reference, the JS is its twin, so phone and server agree on the clock.
No DOM, no sockets: safe to import in isolation.

| Export | Behaviour |
|---|---|
| `estimateOffset(samples)` | JS twin of `lightshow.live.clock.estimate_offset`. `rttMs = (t3 - t0) - (t2 - t1)`, `offsetMs = ((t1 - t0) + (t2 - t3)) / 2` (positive = server clock ahead). Drops negative-RTT samples, picks the **lowest-RTT** survivor, returns `{offsetMs, rttMs, samples}` where `samples` counts the *usable* ones; `null` when none is usable. |
| `lightAt(cues, showMs)` | Binary search over the sorted `[{t_ms, on}]` list (snake_case straight from the snapshot). `false` for an empty list or a time before the first cue; otherwise the `on` of the last cue with `t_ms <= showMs`. |
| `showMsAt(nowMs, offsetMs, t0Ms)` | `nowMs + offsetMs - t0Ms` — negative before the start, past `duration_ms` after the end. |
| `backoffMs(attempt)` | `min(10_000, 1000 * 2 ** attempt)` → 1 s, 2 s, 4 s, 8 s, then 10 s. |
| `createSerialSwitch(apply)` | Serialises slow hardware switches. `set(on)` records the newest wanted state and returns synchronously; while an `apply(on)` is in flight it only replaces the pending state — the intermediate states are dropped, never replayed. A rejection leaves the last confirmed state alone, is swallowed (playback must not stop) and is only retried when the show asks for a different state (or the same one again later), so a permanently failing device cannot spin. Returns `{set, pending}`, `pending` being true while an `apply` runs; the first `set` always applies because nothing is confirmed yet. No DOM, no camera, no timers: the caller supplies the side effect. |

Exported constants (numeric underscore style — the tests grep the literals): `PING_COUNT = 8`,
`PING_SPACING_MS = 100`, `PING_INTERVAL_MS = 10_000`, `MAX_SAMPLES = 16`.

```js
import { estimateOffset, lightAt, showMsAt } from "/player.js";

const { offsetMs } = estimateOffset(samples); // {offsetMs, rttMs, samples} — or null
const on = lightAt(cues, showMsAt(Date.now(), offsetMs, t0Ms));
```

The `null` return is the JS stand-in for the Python `ValueError`: the caller keeps its previous
offset (initially `0`) instead of throwing inside the socket handler.

`createSerialSwitch` is the one helper with a caller-supplied side effect, so it carries its own
tiny example:

```js
const sw = createSerialSwitch((on) => slowHardwareSwitch(on)); // may reject
sw.set(true);
sw.set(false);  // while the first apply runs: only replaces the pending state
sw.set(true);   // the hardware never sees the intermediate "false"
sw.pending;     // true while an apply is in flight
```

## Join and output mode

Everything starts from the `#join` click, because the browser only grants camera and full screen
inside a user gesture. `join()` disables the button and the click handler ignores a second click
(`mode !== null`), so the camera prompt appears at most once.

1. `getUserMedia({video: {facingMode: "environment"}})`; no camera or a refusal resolves to a
   `null` track.
2. **Torch mode** only when `track.getCapabilities?.().torch === true` —
   `applyConstraints({advanced: [{torch: on}]})` through the serial switch (see below). Otherwise
   **screen mode**: `#light` goes white for on and black for off, plus best-effort
   `documentElement.requestFullscreen()` and `navigator.wakeLock.request("screen")`.
3. `#mode` and `#status` show the active output, then the socket connects.

### Torch serialisation and the screen fallback

A torch switch costs 50–150 ms, so at 160 BPM (more than 5 cues/s) naive `applyConstraints` calls
overlap, get rejected and the torch freezes. `lightOn` is therefore the state the **show** wants,
not what the hardware confirmed, and `applyLight(on)` in torch mode only does
`torchSwitch.set(on)` — the one place the torch is touched is `applyTorch(on)`, driven by
`createSerialSwitch`:

- one `applyConstraints` in flight at a time, at most one pending state: a newer cue replaces the
  pending one, so the skipped flashes are dropped rather than replayed late — at 160 BPM the
  hardware may well see only a fraction of the cues, which is fine;
- a rejection is warned, leaves the confirmed state as it was and only gets another try when the
  show asks for a different state;
- `TORCH_FAILURE_LIMIT = 3` consecutive failures, or a camera track whose `readyState === "ended"`
  (also caught by an `ended` listener wired once in `join()`), give up on the torch for good:
  `fallbackToScreen(reason)` sets `mode = "screen"`, relabels `#mode` to
  `Mode: screen (torch failed)`, requests full screen and repaints `#light` with the current
  `lightOn` at once. The camera track and the session are kept, and the torch is never called
  again because `applyLight` no longer routes there.

Torch-off at the end of a show needs no special call site: `stopPlaying()` already runs
`applyLight(false)`, which now goes through `torchSwitch.set(false)` and is applied as soon as the
in-flight call settles. Screen mode stays instant and untouched.

Pitfalls:

- Screen mode is the **common** path, not an edge case: iPhone Safari advertises no torch
  capability. Full screen and the wake lock are best-effort — every rejection is swallowed
  (`.catch`, `?.`), because a refusal must never stop playback.
- The wake lock is requested once, at Join; it is dropped when the page is hidden and not
  re-requested. Re-requesting on a visibility change would be the fix here, not a rewrite.
- The mode and the camera track live for the whole session and **survive reconnects**: never
  re-prompt for the camera or re-enter full screen.

## Clock sync and playback

- Socket URL: `ws[s]://location.host/ws/fan` (scheme from `location.protocol`).
- On `open`: one immediate ping, the rest of a `PING_COUNT` burst `PING_SPACING_MS` apart, then
  `setInterval` at `PING_INTERVAL_MS`. A ping is `{type: "ping", t0: Date.now()}`. All timers live
  in a `Set` and are cancelled on close.
- On `pong`: ignore the frame unless `t0`, `t1`, `t2` are all finite numbers (the server echoes
  `t0` verbatim, floats included — never coerce), stamp `t3 = Date.now()`, keep the last
  `MAX_SAMPLES`, and leave `offsetMs` alone when `estimateOffset` returns `null`.
- On `state`: play only when `state` is `starting`/`running` **and** the timeline has a `cues`
  array, a numeric `duration_ms` and `t0` is a finite number. `armed`, `idle` or a half-filled
  snapshot stops playback, turns the light off and shows the waiting status.
- On `stop`: light off immediately, without waiting for the snapshot that follows.
- Render loop (rAF, at most one run at a time): `on = lightAt(cues, showMsAt(Date.now(), offsetMs,
  t0Ms))`; past `duration_ms` the light goes off, the loop ends and the status resets to waiting.
- On `error` / `close`: null the socket, cancel the ping timers, turn the light off and reconnect
  after `backoffMs(attempt)`; `attempt` resets only on a successful `open`. The status shows the
  delay in whole seconds. Every listener starts with `if (socket !== connection) return;` so a
  stale socket's late events are ignored.

**Never call `applyLight` per animation frame.** A torch `applyConstraints` costs 50–150 ms, so the
loop switches the light only when the cue boolean actually changed (`on !== lightOn`), and the
serial switch drops anything that is skipped while the hardware is still busy.

## DOM contract (`index.html`)

`index.html` must keep `id="light"`, `id="mode"`, `id="status"`, `<button id="join" type="button">`
and the waiting text (`Waiting for the show to start…`, suffixed ` (torch)` / ` (screen)` after
joining). An empty cue list or a time before the first cue is already off via `lightAt`, so the
markup needs no initial light state.

- `player.js` sets `data-phase` (`join`, `waiting`, `starting`, `running`) and `data-mode` (`torch`,
  `screen`) on `<body>` through `setPhase()`, and the inline CSS shows the right text from them.
  From `starting` the page turns black and `#light` becomes visible; while a screen-mode show runs
  the text is hidden, so nothing dims the flash. Keep both rules when restyling.
- Fonts are the phone's own: do not add web fonts, the stadium network is crowded.
- Do **not** put the `disabled` attribute in the markup: the test greps that word out of the whole
  page; the button is disabled from JS at click time instead.
- **Bump `CACHE` in `sw.js` when the shell changes** and add any new shell asset to `SHELL`
  (`/`, `/player.js`, `/stand.js`, `/manifest.webmanifest`), or returning phones keep the old `player.js`.
- Non-fatal problems go through a `console.warn` helper, never an alert or a thrown error that
  would stop the loop.

## Tests (`tests/test_fan_page.py`)

There is no JS runtime in CI and **no browser test of torch/on-screen behaviour**, so the tests are
string assertions over the served files (`TestClient`, `sqlite://`, no lifespan needed): the shell
ids and the absent `disabled`, `GET /player.js` served as `javascript` starting with `/**`, the
five helper signatures (including `createSerialSwitch(apply)` and its `get pending`) and four
constant lines, and the strings `lightshow.live.clock.estimate_offset`, `/ws/fan`,
`applyConstraints`, `request("screen")`. The torch fallback is pinned the same way:
`const TORCH_FAILURE_LIMIT = 3;`, `Mode: screen (torch failed)`, `cameraTrack.readyState ===
"ended"` and the `cameraTrack?.addEventListener?.("ended"` listener. `sw.js` is checked for the
`"<path>"` entries **and** the current cache version (`lightshow-shell-v4`, with no `v3` left
behind). Renaming an export, a constant, a fallback string or an asset path breaks them — change
page and test together, and prove behaviour changes by review.

## Related

- [Fan WebSocket, hub and live show control](lightshow.live.md) — the frames, states and admin routes.
- [Clock sync maths](lightshow.live.clock.md) — the Python reference of `estimateOffset`.
- [Admin page](lightshow.static.admin.md) — the `/admin/` UI, which imports these clock helpers.
- [Show model and cue compiler](lightshow.shows.md) — where the `cues` list comes from.
- [How the show works](../architecture.md) — the whole flow from planning to playback.
- [Wiki index](../index.md)
