"""Password hashing and session tokens for the single admin user.

Nothing here wires up the app: the FastAPI dependency :func:`require_admin` reads the settings
from ``request.app.state.settings`` so later tickets can reuse both the helpers and the
dependency for every ``/api/admin`` route.
"""

import secrets
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from fastapi import HTTPException, Request
from pwdlib import PasswordHash
from pwdlib import exceptions as pwdlib_exceptions

from lightshow.config import Settings

SESSION_COOKIE_NAME = "lightshow_session"
ALGORITHM = "HS256"
MIN_SECRET_KEY_LENGTH = 32

_hasher = PasswordHash.recommended()


def hash_password(plain: str) -> str:
    """Return the argon2 hash of ``plain``."""
    return _hasher.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    """Check ``plain`` against ``hashed``; a malformed hash simply does not verify."""
    try:
        return _hasher.verify(plain, hashed)
    except (pwdlib_exceptions.UnknownHashError, pwdlib_exceptions.HashVerificationError):
        return False


@lru_cache(maxsize=1)
def dummy_password_hash() -> str:
    """A hash nobody knows the password of, so an unknown user costs one verification."""
    return hash_password(secrets.token_urlsafe(32))


def login_enabled(settings: Settings) -> bool:
    """Login needs a password hash and a secret key long enough to sign a token."""
    return bool(settings.admin_password_hash) and (
        len(settings.secret_key.get_secret_value()) >= MIN_SECRET_KEY_LENGTH
    )


def create_session_token(settings: Settings, username: str, now: datetime | None = None) -> str:
    """Sign a session token for ``username``; ``now`` is the test hook for expiry."""
    issued_at = now or datetime.now(UTC)
    expires_at = issued_at + timedelta(minutes=settings.session_ttl_minutes)
    payload = {"sub": username, "iat": issued_at, "exp": expires_at}
    token = jwt.encode(payload, settings.secret_key.get_secret_value(), algorithm=ALGORITHM)
    return str(token)


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail="not authenticated")


def require_admin(request: Request) -> str:
    """Return the admin username, or raise 401 when the session cookie is missing or invalid."""
    settings: Settings = request.app.state.settings
    token = request.cookies.get(SESSION_COOKIE_NAME)
    secret = settings.secret_key.get_secret_value()
    if token is None or not secret:
        raise _unauthorized()
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "iat", "exp"]},
        )
    except jwt.InvalidTokenError:
        raise _unauthorized() from None
    username = payload.get("sub")
    if not isinstance(username, str) or username != settings.admin_username:
        raise _unauthorized()
    return username
