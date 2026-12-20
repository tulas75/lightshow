---
title: How the show works
tags: [architecture, live, shows]
module: lightshow
ticket_id: DEVO-10
updated_at: '2026-12-20'
---
# How the show works

The phones never listen to the music, and the server never sends "on" or "off" per beat: network
delay would scatter the crowd. Instead every phone gets the whole show in advance and plays it on
a clock it shares with the server.

1. **Plan.** The single admin logs in and plans a show as blocks on a BPM grid (for example
   bars 1–8 pulse on every beat, bars 9–16 strobe); the show is saved in SQLite. `lightshow.shows`
   compiles the blocks into a **timeline**: a list of cues with millisecond offsets from the show
   start.
2. **Join.** A fan opens the page (a PWA), taps *Join* and grants camera permission. The player
   picks the output once: the torch when the camera track advertises the `torch` capability,
   otherwise — or as soon as the torch gives up — a full-screen white/black fallback (`#light`,
   best-effort full screen plus a wake lock). It then connects the WebSocket; the timeline arrives
   in the first `state` snapshot (or from `GET /api/live/state`). The page then waits
   ([the player](modules/lightshow.static.fan.md)).
3. **Clock sync.** Over a WebSocket the phone exchanges a few pings with the server and keeps the
   offset between its clock and the server's; the server also counts the connected fans for the
   admin page ([protocol and hub](modules/lightshow.live.md),
   [the maths](modules/lightshow.live.clock.md)).
4. **Start.** The admin arms the show (`POST /api/admin/live/arm` compiles it into a timeline and
   stores it in the app's one `LiveShow`), then presses *Start*: the server picks T0 a few seconds
   ahead and broadcasts a `state` snapshot carrying the timeline and T0 to every connected phone
   ([live control](modules/lightshow.live.md)), and the admin page plays the music at T0. *Stop*
   broadcasts `{"type": "stop"}` followed by the new snapshot.
5. **Play.** Each phone converts T0 to its own clock and switches the light at every cue from an
   animation-frame loop; nothing travels over the network during the show. The light is only
   touched when the cue boolean changes, and the torch is switched one `applyConstraints` at a
   time with at most one pending state, because a torch toggle is slow: on a fast show the
   intermediate flashes are dropped rather than queued. When the socket drops the
   player turns the light off and reconnects with a backoff (1 s, 2 s, 4 s, 8 s, then every 10 s),
   keeping the output and camera track it chose at Join.

## Device limits

- **Torch support.** Web pages can switch the torch on Android Chrome
  (`MediaStreamTrack.applyConstraints({advanced: [{torch: true}]})`), but not on iPhone Safari.
  There the player flashes the screen white in full screen instead.
- **Torch speed.** A torch toggle takes 50–150 ms depending on the phone, so the compiler keeps
  cues at least 150 ms apart; strobes above about 5 Hz are refused. A phone that cannot keep up
  still plays the show: the player never overlaps torch calls, and after three failed switches in
  a row — or a camera track that ends — it switches to the screen for the rest of the session.

## Layout

| Package | Role |
|---|---|
| `lightshow.shows` | Show blocks, the timeline compiler and the `shows` table (pure Python, no I/O). |
| `lightshow.db` | The SQLAlchemy engine, the session dependency and the lifespan. |
| `lightshow.live` | Fan WebSockets, clock sync, start/stop broadcast. |
| `lightshow.api` | Admin API (login, show CRUD, start, stop) and fan API (timeline). |
| `lightshow/static/fan` | The fan PWA: plain HTML and JavaScript (`player.js`), no build step — see [the player](modules/lightshow.static.fan.md). |
| `lightshow/static/admin` | The admin page: planner, Start button, music player — see [the admin page](modules/lightshow.static.admin.md). |
