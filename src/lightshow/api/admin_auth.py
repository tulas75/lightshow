"""Admin authentication routes: login, logout and the current admin."""

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from lightshow.auth import (
    SESSION_COOKIE_NAME,
    create_session_token,
    dummy_password_hash,
    login_enabled,
    require_admin,
    verify_password,
)
from lightshow.config import Settings

router = APIRouter(prefix="/api/admin", tags=["admin"])


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login", status_code=status.HTTP_204_NO_CONTENT)
async def login(payload: LoginRequest, request: Request) -> Response:
    """Start a session: set the session cookie, or fail with the same answer every time."""
    settings: Settings = request.app.state.settings
    # Always verify exactly one hash, so an unknown user and a wrong password look alike.
    hashed = settings.admin_password_hash or dummy_password_hash()
    password_ok = verify_password(payload.password, hashed)
    username_ok = hmac.compare_digest(payload.username.encode(), settings.admin_username.encode())
    if not (password_ok and username_ok and login_enabled(settings)):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid credentials")

    token = create_session_token(settings, settings.admin_username)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        httponly=True,
        samesite="strict",
        path="/",
        secure=settings.cookie_secure,
        max_age=settings.session_ttl_minutes * 60,
    )
    return response


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request) -> Response:
    """Clear the session cookie; no session and no cookie is fine."""
    settings: Settings = request.app.state.settings
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
    )
    return response


@router.get("/me")
async def me(username: Annotated[str, Depends(require_admin)]) -> dict[str, str]:
    """The logged-in admin, or 401."""
    return {"username": username}
