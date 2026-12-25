---
title: lightshow wiki
tags: [wiki]
module: wiki
ticket_id: DEVO-10
updated_at: '2026-12-20'
---
# lightshow wiki

lightshow turns a stadium crowd's phones into a light show: every phone switches its torch (or
its screen) on and off to the music, all in sync.

- [How the show works](architecture.md): the timeline, clock sync and the start signal.
- [Running a show](running-a-show.md): the step-by-step admin guide — log in, plan a show, arm it,
  play the local music at T0 and stop.
- [Deploying with Docker Compose (Elestio)](deploying.md): the container, its settings and the proxy.
- [Show model and cue compiler](modules/lightshow.shows.md): blocks on a BPM grid, the effects and
  the cues the compiler emits.
- [Admin authentication](modules/lightshow.auth.md): the single admin from env, the session cookie,
  `require_admin` and the `/api/admin` routes.
- [Database and show storage](modules/lightshow.db.md): the `shows` table in SQLite, the engine,
  the session dependency and the lifespan that creates the tables.
- [Admin show API](modules/lightshow.api.admin_shows.md): the show CRUD routes (list, create,
  replace, delete) and the timeline route, with their error codes.
- [Fan WebSocket, hub, clock sync and live show control](modules/lightshow.live.md): the public
  `WS /ws/fan` ping/pong protocol, the `FanHub` registry and broadcast, the `LiveShow` state machine
  and the admin arm/start/stop/disarm routes.
- [Clock sync maths](modules/lightshow.live.clock.md): `Sample`, `ClockEstimate` and
  `estimate_offset`, the pure offset/RTT estimation behind the pings.
- [Fan player](modules/lightshow.static.fan.md): the PWA — Join, torch or screen output (torch
  switches serialised, with a fallback to the screen), the JS twins of the clock helpers, the cue
  render loop, reconnect backoff and the service-worker cache.
- [Admin page](modules/lightshow.static.admin.md): the `/admin/` UI — login, the show list and JSON
  block editor with compiler preview, the live panel and the local music scheduled at T0.
- [Tags](tags.md): browse pages by tag and module.

Living documentation of this repository, maintained by Devo and humans. Every page has `tags`
and a `module`.
