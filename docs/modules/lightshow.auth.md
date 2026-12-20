---
title: Admin authentication
tags: [auth, admin, security, settings, jwt, fastapi, cli]
module: lightshow.auth
ticket_id: DEVO-5
updated_at: '2026-12-20'
---
# Admin authentication

There is exactly **one** admin user, defined entirely by settings, and its session is a signed
HttpOnly cookie. Fans never log in.

| File | Role |
|---|---|
| `lightshow.auth` | Password hashing, session tokens, the `require_admin` dependency. No app wiring. |
| `lightshow.api.admin_auth` | The `/api/admin` router: login, logout, me. |
| `lightshow.config` | The `Settings` fields and env vars below. |

Both modules read settings from `request.app.state.settings`, which
`create_app` sets — so tests build a `Settings`, pass it to `create_app` and get the behaviour of
that configuration.

## Settings and env

All under the `LIGHTSHOW_` prefix; every one is also in `.env.example`.

| Setting | Default | Meaning |
|---|---|---|
| `admin_username` | `"admin"` | The only username that can log in. |
| `admin_password_hash` | `""` | Argon2 hash of the admin password; empty disables login. |
| `secret_key` | `SecretStr("")` | Signs the session cookie; must be ≥ 32 characters. |
| `session_ttl_minutes` | `720` | Session lifetime, bounded 5–10080 (validated by `Field`). |
| `cookie_secure` | `False` | Set `true` when the app is served over HTTPS. |

`login_enabled(settings)` is the single definition of "login is disabled": it needs a non-empty
password hash **and** `len(settings.secret_key.get_secret_value()) >= MIN_SECRET_KEY_LENGTH` (32).
Reuse it instead of re-checking the two settings inline.

`secret_key` is a `SecretStr` so it never lands in logs or `repr(settings)`; read it with
`.get_secret_value()`.

## Turning login on

```bash
python -m lightshow hash-password   # asks twice, prints the argon2 hash
```

Paste the output into `LIGHTSHOW_ADMIN_PASSWORD_HASH` and set `LIGHTSHOW_SECRET_KEY` to at least
32 characters (for example `python -c "import secrets; print(secrets.token_urlsafe(32))"`). Leave
either of them empty and every login attempt is refused with 401 — the admin API still exists but
nobody can authenticate.

Running `python -m lightshow` with no argument still starts uvicorn from the `host`/`port`
settings; `hash-password` is the only subcommand. A mismatch prints an error to stderr and exits 1
without printing a hash.

## `lightshow.auth` public surface

- `SESSION_COOKIE_NAME = "lightshow_session"`, `ALGORITHM = "HS256"`,
  `MIN_SECRET_KEY_LENGTH = 32`.
- `hash_password(plain) -> str`, `verify_password(plain, hashed) -> bool` — one module-level
  `pwdlib.PasswordHash.recommended()` (argon2). `verify_password` returns `False` for a malformed
  stored hash instead of raising.
- `dummy_password_hash() -> str` — cached hash nobody knows the password to.
- `login_enabled(settings) -> bool`.
- `create_session_token(settings, username, now=None) -> str` — HS256 JWT with `sub`, `iat`, `exp`.
- `require_admin(request) -> str` — returns the username or raises 401.

`now` exists only as a test hook for expiry: pass `datetime.now(UTC) - timedelta(days=30)` to mint
an already-expired token.

### Protecting a new admin route

```python
from typing import Annotated
from fastapi import Depends
from lightshow.auth import require_admin

AdminDep = Annotated[str, Depends(require_admin)]


@router.get("/api/admin/example")
def example(admin: AdminDep) -> dict[str, str]:
    return {"username": admin}
```

`lightshow/api/admin_shows.py` is the worked example: every one of its routes declares
`_admin: AdminDep` and the 401 test there is parametrised over all of them.

`require_admin` raises 401 `{"detail": "not authenticated"}` when the cookie is missing, the
secret is empty, `jwt.decode` fails (`jwt.InvalidTokenError` covers expired, bad signature and
malformed tokens), or `sub` is not `settings.admin_username`. The decode uses
`options={"require": ["sub", "iat", "exp"]}`, so a token without those claims is rejected even
with a valid signature. Because `sub` is compared to the current username, renaming the admin
invalidates every existing cookie.

## Routes

| Route | Body / auth | Response |
|---|---|---|
| `POST /api/admin/login` | JSON `{"username", "password"}` | 204 + `set-cookie`, or 401 `"invalid credentials"`. |
| `POST /api/admin/logout` | no auth needed | Always 204, clears the cookie. |
| `GET /api/admin/me` | `Depends(require_admin)` | `{"username": "..."}` or 401. |

The session cookie is `httponly`, `samesite="strict"`, `path="/"`, `secure=settings.cookie_secure`,
with `max_age=session_ttl_minutes * 60`. The token is never returned in a response body.

`login` always runs exactly one `verify_password` (falling back to `dummy_password_hash()` when no
hash is configured), compares the username with `hmac.compare_digest`, and only then requires
`login_enabled`. Wrong password, unknown user, empty input and disabled login all return the same
401 body with no `set-cookie`, so the response does not reveal which of them failed.

## Pitfalls

- Return an explicit `Response` from `login`/`logout` (`set_cookie` / `delete_cookie` on it).
  Mixing an injected `Response` with a returned one silently loses the header.
- `delete_cookie` must repeat `path`, `httponly`, `samesite` and `secure`, or the browser keeps the
  cookie it was set with.
- `app.include_router(admin_auth.router)` runs **before** the `/admin` and `/` static mounts in
  `create_app`; a later include would be shadowed by the catch-all `/` mount and `/api/admin/*`
  would return static-file responses.
- `require_admin` is per route, not a router-level guard — new admin routes must add the dependency.
- Do not inline the "login disabled" check: `login_enabled` is what tests and routes rely on.
- `tests/test_auth.py` asserts the failure responses are identical (table-driven
  parametrisation); keep login failures indistinguishable when adding new reasons to fail.

## Related

- [How the show works](../architecture.md) — where the admin login sits in the show flow.
- [Admin show API](lightshow.api.admin_shows.md) — the protected routes that use `require_admin`.
- [Wiki index](../index.md)
