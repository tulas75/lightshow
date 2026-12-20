"""The FastAPI application: API routes first, then the static fan and admin pages."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from lightshow import __version__
from lightshow.api import admin_auth, admin_live, admin_shows, fan
from lightshow.config import Settings
from lightshow.db import lifespan, make_engine
from lightshow.live import FanHub, LiveShow

STATIC_DIR = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="lightshow", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = make_engine(settings.database_url)
    app.state.fan_hub = FanHub()
    app.state.live = LiveShow()

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    app.include_router(admin_auth.router)
    app.include_router(admin_shows.router)
    app.include_router(admin_live.router)
    app.include_router(fan.router)

    # Mounted last: "/" catches every path no route above has claimed.
    app.mount("/admin", StaticFiles(directory=STATIC_DIR / "admin", html=True), name="admin")
    app.mount("/", StaticFiles(directory=STATIC_DIR / "fan", html=True), name="fan")
    return app
