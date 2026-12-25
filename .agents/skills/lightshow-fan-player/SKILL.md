---
name: lightshow-fan-player
description: Use when changing the static fan player in src/lightshow/static/fan (index.html, player.js torch/screen output and clock-synced playback, sw.js, manifest) or tests/test_fan_page.py.
metadata:
  tracked_globs: "src/lightshow/static/fan/index.html src/lightshow/static/fan/player.js src/lightshow/static/fan/sw.js src/lightshow/static/fan/manifest.webmanifest tests/test_fan_page.py"
---
# Fan player (`static/fan/`)

Plain ES module, no build step and no Node tooling: `index.html` + `player.js` + `sw.js` +
`manifest.webmanifest`. `app.py` mounts this directory at `/` (last mount, `html=True`), so the
page links its own files root-relative (`/player.js`, `/sw.js`, `/manifest.webmanifest`) and a new
asset must keep that style. The server side it talks to is the `lightshow-fan-clock` skill.

## `player.js` — exported pure helpers

The clock helpers mirror `lightshow.live.clock` (the Python side is the reference, the JS is the
twin); `createSerialSwitch` is JS-only. Together they are the only JS with logic worth reading
twice:

- `estimateOffset(samples)`: drops negative-RTT samples, picks the **lowest-RTT** survivor, returns
  `{offsetMs, rttMs, samples}` where `samples` counts the *usable* ones; `null` instead of the
  Python `ValueError` when nothing is usable, so the caller keeps its previous offset (initially 0).
  `offsetMs = (t1 - t0 + (t2 - t3)) / 2` — positive when the server clock is ahead of the phone.
- `lightAt(cues, showMs)`: binary search over the sorted `Cue` list (`t_ms`, `on`, snake_case
  straight from the snapshot's `model_dump`), `false` for an empty list or before the first cue.
- `showMsAt(nowMs, offsetMs, t0Ms) = nowMs + offsetMs - t0Ms`; `backoffMs(attempt)` =
  `min(10 s, 1 s · 2^attempt)`.
- `createSerialSwitch(apply)`: serialises slow hardware switches. Closure state `inFlight`,
  `wanted` and `applied` (`null` before the first success). `set(on)` stores `wanted` and returns
  immediately while a flush is running, so the newest cue replaces the pending one and skipped
  flashes are never replayed. `flush()` sets `inFlight` in `try/finally` and loops
  `while (wanted !== applied)`: snapshots `target`, awaits `apply(target)`, records
  `applied = target` **only on success**; on rejection it swallows the error, leaves `applied`
  alone and breaks when `wanted === target` so a permanently failing device cannot spin. Returns
  `{set(on), get pending}` (`pending` true while an apply is in flight). No DOM/camera/timers —
  keep it pure, it is the one piece here that could be unit-tested.
- Constants `PING_COUNT = 8`, `PING_SPACING_MS = 100`, `PING_INTERVAL_MS = 10_000`,
  `MAX_SAMPLES = 16` — keep the numeric underscore style, tests grep the literals.

## Join, output mode and pitfalls

- Everything happens from the `#join` click (`join()`); the button is disabled there and the
  handler ignores a second click (`mode !== null`), so the camera prompt appears at most once.
  `mode` (`torch` / `screen`) and the track live for the whole session and survive reconnects;
  `mode` starts non-null at Join and can only ever change from `torch` to `screen` (permanent
  fallback), never back.
- `getUserMedia({video: {facingMode: "environment"}})`; no camera or a refusal → `null` track.
  Torch mode only when `track.getCapabilities?.().torch === true`, otherwise screen mode —
  iPhone has no torch capability, so the screen fallback is the common path, not an edge case.
- `applyLight(on)` records the state the **show** wants in `lightOn` (not what the hardware
  confirmed) and never blocks: torch mode only does `torchSwitch.set(on)` (the switch is
  `createSerialSwitch(applyTorch)`), screen mode paints `#light` instantly. The render loop still
  calls it only when `on !== lightOn`, never per frame — and `lightOn` being the wanted state is
  what lets the screen pick up correctly after a fallback.
- `applyTorch(on)` is the **only** place the torch is touched. Early return unless
  `mode === "torch"` and there is a track; `cameraTrack.readyState === "ended"` →
  `fallbackToScreen`. Otherwise `await cameraTrack.applyConstraints({advanced: [{torch: on}]})`,
  which costs 50–150 ms and may reject: a rejection bumps `torchFailures` and is rethrown (so the
  serial switch does not record the state as applied), a success resets `torchFailures = 0`.
  `TORCH_FAILURE_LIMIT = 3` consecutive failures → give up on the torch.
- `fallbackToScreen(reason)` is permanent for the session and a no-op when `mode !== "torch"`:
  `warn(reason)`, `mode = "screen"`, label `"Mode: screen (torch failed)"`, best-effort
  fullscreen, then `applyLight(lightOn)` so the screen takes over the wanted state at once. The
  camera track is kept (never stopped) — the torch is simply never called again. Triggers: the
  failure limit, the `ended` check inside `applyTorch`, and the track's `ended` listener added in
  `join`.
- Screen fallback: `#light` is a fixed full-viewport div, white when on and black when off.
  Fullscreen (`documentElement.requestFullscreen`) and `navigator.wakeLock.request("screen")` are
  best-effort: swallow rejections, and keep the `?.`/`.catch` guards so desktop browsers and
  refusals never break playback. Wake lock only works while visible, so re-requesting after a
  visibility change would be a bug fix here, not a rewrite.

## Clock sync and playback

- Socket: `ws[s]://location.host/ws/fan` (scheme from `location.protocol`). Opening burst of
  `PING_COUNT` pings `PING_SPACING_MS` apart (the first immediate, the rest via `setTimeout`), then
  one `setInterval` at `PING_INTERVAL_MS`. Pings are `{type: "ping", t0: Date.now()}`; timers are
  tracked in a `Set` and cancelled on close.
- Pongs: ignore the frame unless `t0`, `t1`, `t2` are all finite numbers (the server echoes `t0`
  verbatim, floats included — never coerce), stamp `t3 = Date.now()`, keep the last `MAX_SAMPLES`,
  and leave `offsetMs` alone when `estimateOffset` returns `null`.
- `state` frames: play only when `state` is `starting`/`running` **and** the timeline has a `cues`
  array, a numeric `duration_ms` and `t0` is a finite number; anything else (`armed`, `idle`, a
  half-filled snapshot) stops playback, turns the light off and shows the waiting status.
- `stop` frames turn the light off immediately, before the snapshot that follows — "immediately"
  means `applyLight(false)` runs synchronously and `lightOn` becomes false at once; in torch mode
  the hardware catches up when the in-flight `applyConstraints` settles (newest state wins).
- Render loop: rAF, one `applyLight` at most per change, and past `duration_ms` the light goes off,
  the loop stops and the status resets. With `state` transitions driving start/stop it runs at most
  once.
- Disconnects (both `error` and `close`) null the socket, cancel the ping timers, stop playback and
  schedule a reconnect with `backoffMs(attempt)`, `attempt` reset only on a successful `open`.
  Every socket listener starts with `if (socket !== connection) return;` — a stale socket's late
  events must be ignored. Status text shows the reconnect delay in whole seconds.
- Status/mode strings come from `waitingStatus()` — `"Waiting for the show to start…"`, suffixed
  with ` (torch)` / ` (screen)` after joining — plus `"Show starting…"`, `"Show running"`,
  `"Joining…"`. Non-fatal problems go through `warn()` (a `console.warn`), never an alert or a
  thrown error that stops the loop.

## `index.html`, `sw.js`, manifest

- `index.html` must keep `id="light"`, `id="mode"`, `id="status"`, `<button id="join"
  type="button">` (no `disabled` attribute in the markup: the test greps that word out of the whole
  page), the waiting-status text, and `<script type="module" src="/player.js"></script>`.
- `player.js` sets `data-phase` / `data-mode` on `<body>` (`setPhase()`); the inline CSS and the
  decorative `stand.js` follow them. `#light` is only visible while starting/running, and `main` is
  hidden while a screen-mode show runs.
- `sw.js`: versioned cache constant (`lightshow-shell-v4`) — **bump it when the shell changes**
  (the player changed here, so v3 → v4) or returning phones keep the old `player.js`, and bump the
  matching test assertion in the same change; the test also asserts the previous version string
  appears nowhere in `sw.js`, so no leftover `v2` comment. `SHELL` precaches `/`, `/player.js`,
  `/manifest.webmanifest` (add any new shell asset there too). The fetch handler is network-first
  with a cache fallback for `GET` only, so a weak stadium network still opens the page.
- `manifest.webmanifest`: `display: "fullscreen"`, `start_url: "/"`, black theme/background.

## Tests (`tests/test_fan_page.py`)

- No JS runtime in CI: the tests are **string assertions** over the served files
  (`TestClient(create_app(Settings(database_url="sqlite://")))`, no lifespan need). They pin the
  exact source text — the five helper signatures (`export function estimateOffset(samples)`,
  `lightAt`, `showMsAt`, `backoffMs`, `export function createSerialSwitch(apply)`) plus the
  literal `get pending`, the four constant lines, the strings
  `lightshow.live.clock.estimate_offset`, `/ws/fan`, `applyConstraints`, `request("screen")`,
  the torch-fallback markers `const TORCH_FAILURE_LIMIT = 3;`,
  `Mode: screen (torch failed)`, `cameraTrack.readyState === "ended"` and
  `cameraTrack?.addEventListener?.("ended"`, the `sw.js` `"<path>"` array entries and
  `const CACHE = "lightshow-shell-v4";` (with `"v3" not in body`) — so renaming an export, a
  constant or an asset path breaks them; change page and test together.
- `player.js` must still start with `/**` (the file's JSDoc header), and `GET /player.js` must
  come back as `javascript`; the tests check both.
- There is no browser test of torch/on-screen behaviour: the fallbacks must stay defensive in the
  code itself, and behaviour changes are verified by review, not by CI.
