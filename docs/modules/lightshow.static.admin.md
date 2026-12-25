---
title: Admin page (login, planner, live control, local music)
tags: [admin, static, javascript, ui, live, music, clock]
module: lightshow.static.admin
ticket_id: DEVO-9
updated_at: '2026-12-20'
---
# Admin page (login, planner, live control, local music)

The page the admin opens at `/admin/`: password login, show CRUD with a JSON block editor and a
compiler preview, a live panel (armed show, state, connected fans) and the start sequence that
plays the admin's **local** music file at T0 on the server clock. Plain ES module in
`src/lightshow/static/admin/`, **no build step, no dependencies, no Node tooling**.

`app.py` mounts the directory at `/admin` (`html=True`) just before the fan mount at `/`, so the
shell is served at `/admin/` and every asset and fetch is **root-relative**: `/admin/admin.css`,
`/admin/admin.js`, `/player.js`, `/api/admin/...`.

| File | Role |
|---|---|
| `index.html` | Markup only: the login form, the hidden `#app` container with the shows panel and the live panel, the two asset links. |
| `admin.js` | Everything else: login, show list and editor, socket and clock sync, music scheduling, arm/start/stop/disarm. |
| `admin.css` | Phone-first dark stylesheet matching the fan page; one breakpoint widens it to two columns. |

No Python source is involved: the page drives routes that already exist —
[Admin authentication](lightshow.auth.md), [Admin show API](lightshow.api.admin_shows.md) and the
admin routes on [Fan WebSocket, hub and live show control](lightshow.live.md). The step-by-step
admin walkthrough is [Running a show](../running-a-show.md).

## The page is public, the API is not

`/admin/` itself needs no session — nothing in the markup is secret. Only the `/api/admin` calls
are guarded by the cookie. `admin.js` therefore keeps both the login form and `#app` in the one
document and toggles `.hidden`; it never navigates away.

## DOM contract (`index.html`)

Ids are pinned by `tests/test_admin_page.py`; rename markup and test together.

- `<h1>lightshow admin</h1>` (also greped by `tests/test_app.py`).
- Login: `<form id="login">`, `#login-username`, `#login-password` (`type="password"`),
  `#login-submit`, `#login-status`.
- App container `<div id="app" hidden>`: `#whoami`, `<button id="logout" type="button">`, the shows
  panel (`#new-show`, `#show-list`, `#editor`, `#show-name`, `#show-bpm`, `#show-beats-per-bar`,
  `#show-blocks`, `#save`, `#preview`, `#editor-message`) and the live panel (`#armed-show`,
  `#live-state`, `#fans`, `<input id="track" type="file" accept="audio/*">`,
  `<audio id="audio" controls>`, `#start`, `#stop`, `#disarm`, `#live-message`, `#clock`).
- `<button id="start" type="button" disabled>` keeps `disabled` **in the markup**; JS enables it from
  `renderLive()` when a show is armed and a track is loaded.

- `#live-score` and `#editor-score` are canvases painted by `paintScore()`: the armed show from its
  compiled cues with a playhead, and a sketch of the blocks being typed. The sketch does not
  validate anything; the compiler does.
- `renderLive()` mirrors the live state to `data-live` on `<body>` for the stylesheet.
- On narrow screens `.transport` (Start, Stop, Disarm) is fixed to the bottom and `#app` has bottom
  padding for it. Controls are at least 2.75rem high with 1rem text, so iPhone does not zoom.

## Login and session

- On load `GET /api/admin/me`: 200 → `enterApp(username)` (hide the form, show `#app`, load the
  shows, refresh the fan count); anything else → the login form.
- Submit → `POST /api/admin/login` `{username, password}`: 204 clears the password field and enters
  the app, 401 shows `invalid credentials`, other errors show the server's message.
- `#logout` → `POST /api/admin/logout` then the form again.
- `adminFetch(path, options)` is the **only** way to call the admin API: `credentials:
  "same-origin"`, a network error returns `null`, and **any 401 calls `showLogin()`** — an expired
  cookie drops back to the form from anywhere. Callers check `null` before `response.ok`.
- `loggedIn` gates the 2 s fan-count poll (`FANS_POLL_MS`), so nothing hits the API on the login
  screen.

## Show editor

State is `editingId` (`null` = unsaved new show). *New show* seeds the editor with
`EXAMPLE_BLOCKS` (`[{"start_bar": 1, "bars": 4, "effect": {"type": "on"}}]`), BPM 120 and 4 beats
per bar; *Edit* loads `GET /api/admin/shows/{id}` and pretty-prints the blocks into the textarea.

- *Save* parses the textarea with `JSON.parse` **locally first** (invalid JSON → message, no
  request), then `POST /api/admin/shows/` when new or `PUT /api/admin/shows/{id}` when editing; the
  returned `id` becomes `editingId`, then the list reloads. 409 (duplicate name) and 422 (validation
  or compiler failure) show the body's `detail` in `#editor-message` and reload the list — the
  stored show is untouched.
- *Preview* calls `GET /api/admin/shows/{id}/timeline` and reports `N cues, X s`. Only that route
  compiles, so an unsaved show is refused locally with `save first`.
- *Delete* asks with `confirm(` and resets the editor when the deleted show was being edited.
- Rows show name, BPM, block count and duration (`formatSeconds`: milliseconds → seconds, one
  decimal, no trailing zeros) plus Edit / Delete / Arm buttons.
- `errorDetail(response)` renders both shapes of `detail`: a compiler string, or a FastAPI
  validation list of `{msg}` items joined with `; `.

## Live state, clock and music

- The page opens the **public fan socket** `/ws/fan` (scheme from `location.protocol`) on load and
  reconnects after `RECONNECT_MS` (3 s) on close. No polling for the live state: the `state` frames
  (one on connect, one per arm/start/stop/disarm broadcast) drive `#armed-show`, `#live-state` and
  the Start button.
- The clock is the phones' clock: `import { estimateOffset, MAX_SAMPLES, PING_COUNT,
  PING_INTERVAL_MS, PING_SPACING_MS } from "/player.js";` — the offset maths and ping constants are
  shared with the fan player, never reimplemented here (`player.js` does nothing on import when the
  fan page's `#join` is absent). The admin page runs its own ping loop with those constants; `pong`
  frames fold a sample into `estimateOffset`, and `#clock` stays `clock: not synced` until one is
  usable. Ping timers live in a `Set` and are cancelled on close; every socket listener starts with
  `if (socket !== connection) return;` so a stale socket is ignored.
- `starting` → `scheduleMusic(t0)`: `delayMs = max(0, t0 - (Date.now() + offsetMs))`, a countdown
  beside the live panel, then `playMusic()` from `currentTime = 0` in a `setTimeout`. `scheduledT0`
  guards against rescheduling the same start on a repeated frame.
- `running` → catch up only: when the audio is paused (page reloaded mid-show) set `currentTime` to
  the elapsed show time and play. `armed`/`idle` or a non-numeric `t0` → cancel the timer and pause.
- The server's `stop` frame pauses the music at once, without waiting for the following snapshot.
- *Start* posts `{}` to `/api/admin/live/start`, reads `{t0, server_now}` and, when no pong has
  landed yet, seeds `offsetMs = server_now - Date.now()` — better than assuming no offset.
- *Arm* / *Disarm* / *Stop* POST and then feed the snapshot they return through the same
  `handleState`, so the UI updates before the broadcast arrives. Arm/Disarm 409
  (`show is starting or running`) and 422 messages go to `#live-message`; editor errors go to
  `#editor-message`.
- *Music file* stays in the browser: `handleTrackChange` revokes the previous `createObjectURL`
  handle, sets `audio.src`, calls `audio.load()` and flips `trackLoaded` (clearing the input removes
  `src` again). Nothing is ever uploaded.
- `unlockAudio()` plays the track muted for an instant inside the Start tap: phone browsers only
  allow the later play at T0 on an element that a tap has already played.
- `playMusic()` swallows a browser autoplay refusal and tells the admin to press play on the audio
  player.

## Pitfalls when changing this page

- **Never drop the `[hidden] { display: none !important; }` rule in `admin.css`.** The author rules
  set `display: flex` on `form`, `#editor` and `#live-panel`, which would beat the UA `[hidden]`
  rule and leave `#app` visible while logged out. Keep it when adding display rules to anything
  toggled with `hidden`.
- **No alerts, nothing thrown at the user.** Non-fatal problems go through `warn()`
  (`console.warn`); every async handler is attached as `handler().catch(warn)`.
- The DOM helpers `byId` / `setText` / `setValue` / `valueOf` tolerate a missing element, so an id
  typo fails **silently** — check it against `index.html`.
- Keep the defensive guards (missing elements, socket identity, autoplay `.catch`): there is no
  browser test, so review is the only place behaviour is verified.
- Status lines (`#login-status`, `#editor-message`, `#live-message`, `#clock`) share one amber
  style and a `min-height`, so messages do not shift the layout.

## Tests (`tests/test_admin_page.py`)

No JS runtime and no lifespan needed: a plain `TestClient(create_app(Settings(
database_url="sqlite://")))` fetches `/admin/`, `/admin/admin.js` and `/admin/admin.css`. The
assertions are **string checks** over that text — the `<h1>` and markup tags, the element ids, the
exact `/player.js` import line, the admin API paths, and the strings `invalid credentials`,
`confirm(`, `JSON.parse`, `save first`, `createObjectURL`, `revokeObjectURL`, `console.warn`,
`/ws/fan`, `PING_SPACING_MS`. Renaming an id, an endpoint or one of those strings means changing
page and test together.

## Related

- [Running a show](../running-a-show.md) — the admin's step-by-step guide for this page.
- [Admin authentication](lightshow.auth.md) — the login routes and `require_admin`.
- [Admin show API](lightshow.api.admin_shows.md) — the CRUD and timeline routes the editor calls.
- [Fan WebSocket, hub and live show control](lightshow.live.md) — `WS /ws/fan` and the arm/start/
  stop/disarm routes.
- [Fan player](lightshow.static.fan.md) — `/player.js`, whose offset maths this page imports.
- [How the show works](../architecture.md) — the whole flow from planning to playback.
- [Wiki index](../index.md)
