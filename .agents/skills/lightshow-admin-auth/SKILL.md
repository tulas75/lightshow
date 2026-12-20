---
name: lightshow-admin-auth
description: Use when changing lightshow.admin auth (passwords, session tokens/cookie, require_admin, /api/admin/login|logout|me) or its settings and env vars.
metadata:
  tracked_globs: "src/lightshow/auth.py src/lightshow/api/admin_auth.py tests/test_auth.py .env.example"
---
# Admin authentication

One admin user from the environment, one HttpOnly session cookie. `auth.py` holds the helpers and
the `require_admin` dependency and wires up nothing; `api/admin_auth.py` is the router. Both read
settings from `request.app.state.settings`.

## Settings and env

- `admin_username` (`"admin"`), `admin_password_hash` (`""`), `secret_key: SecretStr` (`""`),
  `session_ttl_minutes` (720, bounded 5–10080), `cookie_secure` (`False`); all under
  `LIGHTSHOW_`. Every new one goes into `.env.example` with how to produce its value.
- `login_enabled(settings)` is true only with a non-empty password hash AND
  `len(secret_key.get_secret_value()) >= MIN_SECRET_KEY_LENGTH` (32). That is the single
  definition of "login disabled" — reuse it, do not re-check the settings inline.
- Never leak the key: read it with `.get_secret_value()`, and tests assert it is absent from
  `repr(settings)`.

## Tokens and the dependency (`auth.py`)

- `SESSION_COOKIE_NAME = "lightshow_session"`, `ALGORITHM = "HS256"`, one module-level
  `PasswordHash.recommended()` (argon2) shared by `hash_password`/`verify_password`.
- `verify_password` returns `False` for a malformed stored hash (`UnknownHashError`,
  `HashVerificationError`) instead of raising.
- `dummy_password_hash()` is `@lru_cache(maxsize=1)` on purpose: it lets login spend exactly one
  verification for an unknown user, so timing does not reveal whether the username exists.
- `create_session_token(settings, username, now=None)` signs `sub`/`iat`/`exp`; `now` exists
  only as the expiry test hook.
- `require_admin(request) -> str` raises 401 `{"detail": "not authenticated"}` when the cookie is
  missing, the secret is empty, `jwt.decode` fails (`jwt.InvalidTokenError`), or `sub` is not the
  configured admin. Decode with `options={"require": ["sub", "iat", "exp"]}` so a token without
  those claims is rejected. `sub` must equal `settings.admin_username`, so renaming the admin
  invalidates old cookies.

## Routes (`api/admin_auth.py`)

- `POST /api/admin/login`: always exactly one `verify_password` (fall back to
  `dummy_password_hash()` when no hash is configured), compare the username with
  `hmac.compare_digest`, then require `login_enabled`. Every failure is the same 401
  `{"detail": "invalid credentials"}` with no `set-cookie`.
- On success return an explicit `Response(status_code=204)` and `set_cookie(...)` on it:
  `httponly=True`, `samesite="strict"`, `path="/"`, `secure=settings.cookie_secure`,
  `max_age=settings.session_ttl_minutes * 60`. Do not return the token in the body.
- `POST /api/admin/logout` is 204 even with no session or login disabled; `delete_cookie` repeats
  the same `path`/`httponly`/`samesite`/`secure` attributes or the browser keeps the cookie.
- `GET /api/admin/me` returns `{"username": ...}` from `Depends(require_admin)`; new admin routes
  add the same dependency per route (no router-level guard yet).
- Admin API paths live under `/api/admin`, so they must be included before the `/` static mount
  in `create_app`.

## Tests (`tests/test_auth.py`)

- Build settings with a helper: `database_url="sqlite://"`, `admin_password_hash=hash_password(pw)`
  and a 32-char `secret_key`; a module-scoped fixture keeps the argon2 hashing cost down.
- Drive the dependency by setting `client.cookies.set(SESSION_COOKIE_NAME, token)`; get an expired
  token via `create_session_token(..., now=datetime.now(UTC) - timedelta(days=30))`.
- Table-driven parametrisation asserts the identical 401 body for wrong password, unknown user and
  empty input — keep login failures indistinguishable.
