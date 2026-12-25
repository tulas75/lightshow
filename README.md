# lightshow

Phones in a stadium crowd switch their torch on and off to the music, all in sync. The admin
plans the show and starts it; the fans just open the page. See
[docs/architecture.md](docs/architecture.md) for how it works.

## Run locally

```sh
uv sync
uv run python -m lightshow          # http://127.0.0.1:8000 (fan page), /admin (admin page)
```

Settings come from `LIGHTSHOW_*` environment variables or a `.env` file (see `.env.example`).

## Deploy

`docker-compose.yml` runs the app behind an HTTPS proxy such as Elestio's:
see [docs/deploying.md](docs/deploying.md).

## Checks

```sh
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
uvx pyright@1.1.414 --pythonpath .venv/bin/python
uvx --with mkdocs-material==9.8.2 mkdocs@1.6.1 build --strict --site-dir /tmp/lightshow-site
```

## Built with Devo

Features are built by Devo from Plane tickets as pull requests into `dev`. Agent guidance lives in
`.agents/skills/`, and the wiki in `docs/`.
