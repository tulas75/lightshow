"""``python -m lightshow``: serve the app with uvicorn, or run the ``hash-password`` helper."""

import argparse
import getpass
import sys
from collections.abc import Sequence

import uvicorn

from lightshow.auth import hash_password
from lightshow.config import Settings


def hash_password_command() -> None:
    """Ask for a password twice and print its hash for ``LIGHTSHOW_ADMIN_PASSWORD_HASH``."""
    password = getpass.getpass("Password: ")
    repeated = getpass.getpass("Password: ")
    if password != repeated:
        print("Passwords do not match.", file=sys.stderr)
        raise SystemExit(1)
    print(hash_password(password))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="lightshow", description="lightshow server and helpers")
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser(
        "hash-password",
        help="print an argon2 hash of a password for LIGHTSHOW_ADMIN_PASSWORD_HASH",
    )
    args = parser.parse_args(argv)

    if args.command == "hash-password":
        hash_password_command()
        return

    settings = Settings()
    uvicorn.run("lightshow.app:create_app", factory=True, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
