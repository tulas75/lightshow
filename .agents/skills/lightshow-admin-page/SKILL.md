---
name: lightshow-admin-page
description: Use when changing the static admin page in src/lightshow/static/admin (index.html, admin.js, admin.css) or tests/test_admin_page.py — login, show editor, arm/start/stop with local music.
metadata:
  tracked_globs: "src/lightshow/static/admin/index.html src/lightshow/static/admin/admin.js src/lightshow/static/admin/admin.css tests/test_admin_page.py"
---
# Admin page (`static/admin/`)

Plain ES module, no build step and no Node tooling: `index.html` + `admin.js` + `admin.css`.
`app.py` mounts this directory at `/admin` (`html=True`) just before the fan mount at `/`, so the
page lives at `/admin/` and every asset and fetch is **root-relative** (`/admin/admin.css`,
`/admin/admin.js`, `/player.js`, `/api/admin/...`). The APIs it drives are described in the
`lightshow-admin-auth`, `lightshow-show-storage` and `lightshow-live-control` /
`lightshow-fan-clock` skills.

## Page shell (`index.html`)

- `<h1>lightshow admin</h1>` and the ids below are pinned by the tests — rename markup and test
  together. Login: `<form id="login">`, `#login-username`, `#login-password` (`type="password"`),
  `#login-submit`, `#login-status`. The app container is `<div id="app" hidden>` and holds
  `#whoami`, `<button id="logout" type="button">`, the shows panel (`#new-show`, `#show-list`,
  `#editor`, `#show-name`, `#show-bpm`, `#show-beats-per-bar`, `#show-blocks`, `#save`, `#preview`,
  `#editor-message`) and the live panel (`#armed-show`, `#live-state`, `#fans`,
  `<input id="track" type="file" accept="audio/*">`, `<audio id="audio" controls>`,
  `<button id="start" type="button" disabled>`, `#stop`, `#disarm`, `#live-message`, `#clock`).
- `#start` keeps the `disabled` attribute **in the markup**: JS enables it from `renderLive()`
  (`liveState === "armed" && trackLoaded`). The test greps that exact button tag.
- The login form and `#app` both live in the one page; `admin.js` toggles `.hidden`, it never
  navigates. `#track` stays local — the music file is never uploaded.

## `admin.css`

- Dark, plain CSS. Author rules set `display: flex` on `form`, `#editor` and `#live-panel`, which
  would beat the UA `[hidden]` rule and leave `#app` visible while logged out — the
  `[hidden] { display: none !important; }` rule at the top is load-bearing; keep it when adding
  display rules to anything toggled with `hidden`.
- Status lines (`#login-status`, `#editor-message`, `#live-message`, `#clock`) share one amber
  style and a `min-height` so messages do not shift the layout.

- Phone first: `.transport` (Start/Stop/Disarm) is fixed to the bottom below 56rem and `#app` pads for
  it; keep controls at least 2.75rem high with 1rem text.
- `#live-score` / `#editor-score` canvases are painted by `paintScore()`; `unlockAudio()` must stay
  inside the Start tap, before the first `await`, or phones refuse the music at T0.

## `admin.js` structure

- Starts with the file's JSDoc header (`/**`); `test_admin_module_is_served` checks both that and
  the `javascript` content type. Everything else is small named functions plus a final `init()`
  call; `init()` wires listeners, resets the editor, renders, connects the socket, starts the
  fan-count interval and then calls `checkSession()`.
- Non-fatal problems go through `warn()` (`console.warn`) — the test greps `console.warn` — and
  every async handler is attached as `handler().catch(warn)`: no alerts, nothing thrown at the user.
- DOM helpers `byId` / `setText` / `setValue` / `valueOf` tolerate a missing element, so a typo in
  an id fails silently — check the id against `index.html`.
- `adminFetch(path, options)` is the only way to call the admin API: `credentials: "same-origin"`,
  network errors → `null`, and **any 401 calls `showLogin()`** and returns `null`, so an expired
  cookie drops back to the login form from anywhere. Callers check `null` before `response.ok`;
  use `errorDetail(response)` for messages (it renders a compiler string `detail` and a FastAPI
  validation list of `{msg}` items).
- Login: `/api/admin/me` on load (200 → `enterApp(username)`, anything else → login form); login
  POST answers 204 on success or 401 `invalid credentials`; logout POSTs then shows the form.
  `loggedIn` gates `refreshFans()` so the 2 s poll (`FANS_POLL_MS`) is silent on the login screen.

## Show editor

- State is `editingId` (`null` = unsaved new show). `newShow()` seeds the editor with
  `EXAMPLE_BLOCKS` (`[{start_bar: 1, bars: 4, effect: {type: "on"}}]`), BPM 120, 4 beats per bar.
- Save: `POST /api/admin/shows/` when `editingId === null`, else `PUT /api/admin/shows/{id}`;
  the blocks textarea is parsed with `JSON.parse` **locally first** (invalid JSON → message, no
  request). On success the returned `id` becomes `editingId`, then `loadShows()`.
- Preview: `GET /api/admin/shows/{id}/timeline`, refused locally with `"save first"` while
  `editingId === null` (the string is pinned); success shows cue count and seconds.
- Delete confirms with `confirm(` (pinned) and resets the editor with `newShow()` when it was the
  show being edited. Show rows render name, BPM, block count, duration via `formatSeconds`
  (milliseconds → seconds, one decimal, no trailing zeros) plus Edit / Delete / Arm buttons.

## Live state, music and clock

- The page opens the **public fan socket** `/ws/fan` (scheme from `location.protocol`, same as
  `player.js`) and runs its own ping loop: an opening burst of `PING_COUNT` pings `PING_SPACING_MS`
  apart, then `PING_INTERVAL_MS`. It imports `estimateOffset`, `MAX_SAMPLES`, `PING_COUNT`,
  `PING_INTERVAL_MS`, `PING_SPACING_MS` from `/player.js` with one exact import statement the test
  pins — the offset maths and constants are shared with the phones, never reimplemented here. See
  the `lightshow-fan-player` skill for their semantics; keep the ping timers in the `Set` and
  cancel them on close, and ignore frames from a socket that is no longer `socket`.
- `handleMessage` switches on `pong` / `state` / `stop` / `error`. `pong` folds a sample, updates
  `offsetMs`/`rttMs` and sets `clockSynced`; `#clock` stays `clock: not synced` until then.
- `state` frames drive everything: `renderLive()` sets `#armed-show`, `#live-state` and the Start
  button. Not `starting`/`running` (or no numeric `t0`) → cancel the timer and pause the music.
  `starting` → `scheduleMusic(t0)`; `running` → only catch up (set `currentTime` to the elapsed
  show time) when the audio is paused, e.g. after a reload.
- `scheduleMusic(t0)` guards with `scheduledT0` so a repeated frame cannot reschedule the same
  start, computes `delayMs = max(0, t0 - (Date.now() + offsetMs))`, shows the countdown and plays
  from `currentTime = 0` in a `setTimeout`. `startShow()` posts `{}` to `/api/admin/live/start`,
  reads `{t0, server_now}`, and seeds `offsetMs = server_now - Date.now()` when no pong has
  arrived yet.
- `handleStopFrame` (the server's `stop` frame) and every non-live state pause the audio at once;
  `playMusic()` swallows a browser autoplay refusal and tells the admin to press play on the player.
- Music file: `handleTrackChange` builds an object URL (revoked with `revokeObjectURL` on every
  change, pinned) and calls `audio.load()`; clearing the input removes `src` again. `trackLoaded`
  is what makes Start clickable.
- Fan count comes from `GET /api/admin/live/fans` (`{"connected": n}`); arm/disarm/stop POSTs
  render the snapshot they return through the same `handleState`, so the UI updates without waiting
  for the broadcast. Arm 409/422 messages go to `#live-message`, editor errors to `#editor-message`.

## Tests (`tests/test_admin_page.py`)

- No JS runtime and no lifespan needed: a plain `TestClient(create_app(Settings(
  database_url="sqlite://")))` fetches `/admin/`, `/admin/admin.js` and `/admin/admin.css`, and the
  tests are **string assertions** over that text — the pinned `<h1>` and markup tags, the element
  ids, the exact `/player.js` import line, the API paths (`/api/admin/me`, `/login`, `/logout`,
  `/shows/`, `/timeline`, `/live/fans|arm|disarm|start|stop`), and the strings `invalid
  credentials`, `confirm(`, `JSON.parse`, `save first`, `createObjectURL`, `revokeObjectURL`,
  `console.warn`, `/ws/fan`, `PING_SPACING_MS`.
- Renaming an id, an endpoint or one of those strings breaks the tests: change page and test
  together. Like the fan page, behaviour has no browser test — keep the defensive guards (missing
  elements, replay/autoplay `catch`, socket identity checks) in the code, since review is the only
  place they are verified.
