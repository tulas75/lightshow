---
title: Deploying with Docker Compose (Elestio)
tags: [guide, admin, howto]
module: lightshow
updated_at: '2026-12-25'
---
# Deploying with Docker Compose (Elestio)

`docker-compose.yml` builds one container from the `Dockerfile` and serves plain HTTP. Elestio's
managed nginx adds HTTPS in front of it, which the phones need: browsers only allow the camera,
and so the torch, on a secure page.

## 1. Prepare the secrets

On your own computer:

```sh
uv run python -m lightshow hash-password
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

## 2. Set the environment variables

| Variable | Value |
|---|---|
| `LIGHTSHOW_ADMIN_PASSWORD_HASH` | The hash, **in single quotes**: `'$argon2id$v=19$...'`. Required. |
| `LIGHTSHOW_SECRET_KEY` | The random string, at least 32 characters. Required. |
| `LIGHTSHOW_ADMIN_USERNAME` | Optional, `admin` by default. |
| `LIGHTSHOW_SESSION_TTL_MINUTES` | Optional, `720` by default. |
| `LIGHTSHOW_PUBLISHED_PORT` | Optional, `8000` by default: the port the proxy forwards to. |

Without the single quotes Compose treats every `$` in the hash as a variable, and login answers
`invalid credentials`. To see what the container receives, run
`docker compose config | grep PASSWORD_HASH`: it must still start with `$argon2id` (Compose may
print each `$` twice).

## 3. Point the proxy at the app

- Target: `172.17.0.1`, port `8000`, protocol HTTP; public side: HTTPS on 443.
- WebSockets must pass through on `/ws/fan`. If the admin page stays on `clock: not synced`, the
  proxy is not forwarding the `Upgrade` and `Connection` headers.
- Run **one** instance. The armed show and the connected phones live in the memory of one process,
  and a redeploy or restart drops the armed show, so never deploy during an event.

## 4. After the first deploy

The database starts empty. Open `/admin/`, log in and recreate the shows (the files in `shows/`
hold the values to paste). Shows are kept in the `lightshow-data` volume and survive redeploys;
check that your backup plan covers Docker volumes.

## Try it on your own computer

Put the two secrets in a separate file, for example `.env.docker`, together with:

```sh
LIGHTSHOW_BIND=127.0.0.1
LIGHTSHOW_COOKIE_SECURE=false
```

then run `docker compose --env-file .env.docker up --build` and open `http://127.0.0.1:8000/`.

## Related

- [Running a show](running-a-show.md): what to do once the app is up.
- [Wiki index](index.md)
