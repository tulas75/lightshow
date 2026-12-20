---
title: lightshow wiki
tags: [wiki]
module: wiki
ticket_id: DEVO-4
updated_at: '2026-12-20'
---
# lightshow wiki

lightshow turns a stadium crowd's phones into a light show: every phone switches its torch (or
its screen) on and off to the music, all in sync.

- [How the show works](architecture.md): the timeline, clock sync and the start signal.
- [Show model and cue compiler](modules/lightshow.shows.md): blocks on a BPM grid, the effects and
  the cues the compiler emits.
- [Admin authentication](modules/lightshow.auth.md): the single admin from env, the session cookie,
  `require_admin` and the `/api/admin` routes.
- [Tags](tags.md): browse pages by tag and module.

Living documentation of this repository, maintained by Devo and humans. Every page has `tags`
and a `module`.
