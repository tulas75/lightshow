"""``python -m lightshow``: serve the app with uvicorn."""

import uvicorn

from lightshow.config import Settings


def main() -> None:
    settings = Settings()
    uvicorn.run("lightshow.app:create_app", factory=True, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
