---
title: Running a show
tags: [guide, admin, live, music, howto]
module: lightshow
ticket_id: DEVO-9
updated_at: '2026-12-20'
---
# Running a show

How the admin plans a show, arms it and starts it with the music playing on every phone's beat.
The admin page lives at `/admin/`; the fans open `/`. For the whole picture of what happens when
Start is pressed, see [How the show works](architecture.md).

## 1. Configure the admin login

The admin user comes from the environment (or a `.env` file, see `.env.example`); fans never log
in. Two settings must both be set or admin login stays disabled and every `/api/admin` call is a
401:

1. `LIGHTSHOW_ADMIN_PASSWORD_HASH` — make one with the built-in helper (it asks for the password
   twice and prints an argon2 hash):

   ```sh
   uv run python -m lightshow hash-password
   ```

2. `LIGHTSHOW_SECRET_KEY` — signs the session cookie, at least 32 characters:

   ```sh
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

`LIGHTSHOW_ADMIN_USERNAME` defaults to `admin`. Set `LIGHTSHOW_COOKIE_SECURE=true` when the server
is reached over HTTPS (a phone in the crowd should be). The session lasts
`LIGHTSHOW_SESSION_TTL_MINUTES` (720 by default). The details are on
[Admin authentication](modules/lightshow.auth.md).

## 2. Start the server

```sh
uv run python -m lightshow
```

- Fan page: `http://127.0.0.1:8000/` (a fan taps *Join* there).
- Admin page: `http://127.0.0.1:8000/admin/`.
- Shows are stored in SQLite (`LIGHTSHOW_DATABASE_URL`); the armed show, its timeline and the
  connected fans live **in memory, per process**. Run one worker: a second worker would have its
  own armed show and fan count, and a restart drops the armed show (the stored shows survive).

## 3. Log in

Open `/admin/` and log in. The page itself is public — nothing in it is secret — but every
`/api/admin` request needs the session cookie. On load the page asks `GET /api/admin/me`: a 200
shows the app, a 401 shows the login form. A wrong username or password answers `invalid
credentials`; *Log out* clears the cookie and returns to the form.

## 4. Plan a show

A show is a name, a tempo grid (BPM 40–220, default 4 beats per bar) and a list of blocks. A block
covers whole bars and plays one effect (`on`, `off`, `pulse` with a `duty`, or `strobe` with a
`rate_hz` up to 5). Blocks may not overlap.

*New show* starts with an example; *Edit* loads a stored show into the same editor. The blocks box
is plain JSON:

```json
[
  {"start_bar": 1, "bars": 4, "effect": {"type": "pulse", "duty": 0.5}},
  {"start_bar": 5, "bars": 4, "effect": {"type": "strobe", "rate_hz": 2}}
]
```

- *Save* checks the JSON in the browser, then stores the show (`POST /api/admin/shows/`, or `PUT
  /api/admin/shows/{id}` when editing). A bad layout, a name another show already uses or an
  out-of-range BPM shows the server's message in the editor and reloads the list: the stored show
  is left untouched.
- *Preview* compiles the **saved** show through `GET /api/admin/shows/{id}/timeline` and reports
  `N cues, X s`, or the compiler's message. Only the timeline route compiles, so a new show has to
  be saved first (`save first`).
- *Delete* asks for confirmation and removes the show.

The effects and the compiler are on [Show model and cue compiler](modules/lightshow.shows.md); the
routes on [Admin show API](modules/lightshow.api.admin_shows.md).

## 5. Get the fans in

Fans open `/` on their phones and tap *Join* (once): the camera permission picks the torch where
the phone has one, otherwise the screen flashes white/black in full screen. The admin page counts
the connected phones (refreshed every 2 seconds) — those are the phones in the room right now.

The count includes the admin page itself.

## 6. Arm the show

Press *Arm* on a show row (`POST /api/admin/live/arm`). The Live panel shows the armed show's name
and the state (`armed`, then `starting`, `running`); the page follows these changes from the
public `WS /ws/fan` state frames, not from polling. *Disarm* drops the armed show. Both are
refused with `show is starting or running` (409) while a show is under way, and the message shows
beside the Live panel.

## 7. Pick the music

Choose an audio file under *Music file*. The file stays in the browser: the page plays it from a
local object URL and never uploads it. *Start* is enabled only when a show is armed **and** a
track is loaded, and disabled again while the show is starting or running.

## 8. Start

Press *Start*. The server picks T0 three seconds ahead (the `/api/admin/live/start` `lead_ms`
body, 1000–10000) and broadcasts the compiled timeline and T0 to every connected phone. The admin
page syncs its clock over the same public WebSocket the fans use and schedules the local file to
play at T0 on the **server** clock — that is why the music and the phones stay together even if
the laptop's clock is off. `#clock` in the Live panel shows the current offset (`+` means the
server clock is ahead) and round-trip time; `clock: not synced` means no ping/pong sample has
landed yet, so don't press Start until it has a value.

Under the buttons, `#countdown` shows `starts in X s` until T0, then the elapsed and total time
(`12.5 s / 64 s`), and `finished` after the last cue. The page works these out from T0 and the
timeline length on its own, because the server sends no message at T0 or at the end of the show.

Keep the admin page open and connected for the whole show: it reconnects after a drop, and a
reconnect mid-show catches the music up to where the phones are. If the browser refuses to start
the audio without a fresh gesture, the page says so beside the Live panel — press play on the
audio player.

## 9. Stop and finish

*Stop* broadcasts `{"type": "stop"}` to the phones, sends the armed state again and pauses the
music at once. The show stays **armed** for another start. After the last cue the phones switch
off on their own; the server reports the show as `armed` again, so it can simply be started
again, or *Disarm* it.

The admin page works on a phone too: *Start*, *Stop* and *Disarm* stay at the bottom of the screen.
Keep that phone unlocked with the page in front for the whole show.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `invalid credentials` on a correct password | `LIGHTSHOW_ADMIN_PASSWORD_HASH` is empty or `LIGHTSHOW_SECRET_KEY` is shorter than 32 characters — login is disabled. |
| Fans connect but the phones stay dark | No show armed, or the start was refused (`start` answers 409 `no show armed`). |
| Music starts late or early | `clock: not synced` — the ping/pong estimate never landed; wait for an offset before starting. |
| Some fans are missing from the count | They opened the page but have not tapped *Join* yet, or the server runs more than one worker process. |
| A phone shows `Mode: screen (torch failed)` | Its torch could not keep up or the camera was taken away: after three failed switches in a row the player uses the screen for the rest of the session. Test fast shows (for example a 160 BPM pulse) on the phones you expect before the match. |
| The armed show vanished | The server restarted: live state is in memory. Re-arm the stored show. |

## Related

- [Admin page](modules/lightshow.static.admin.md) — the page itself: markup ids, the module's
  structure and the pitfalls behind the behaviour described here.
- [How the show works](architecture.md) — the timeline, clock sync and the start signal.
- [Admin authentication](modules/lightshow.auth.md) — the admin user, the cookie and the routes.
- [Fan WebSocket, hub and live show control](modules/lightshow.live.md) — the frames, states and
  admin arm/start/stop/disarm routes.
- [Fan player](modules/lightshow.static.fan.md) — what the phones do.
- [Wiki index](index.md)
