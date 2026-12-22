"""``scai-migrate``: run Alembic migrations as the schema-owner role.

Reads ``SCAI_MIGRATION_DATABASE_URL`` (the `scai_migrator` role, never the runtime role).
Examples::

    scai-migrate                       # upgrade to head
    scai-migrate downgrade -1
    scai-migrate current
    scai-migrate heads                 # CI requires exactly one head
    scai-migrate upgrade head --sql    # print SQL without connecting (for review)
    scai-migrate revision -m "add supplier table"
"""

import argparse
import logging
from importlib.resources import files

from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from scai.config import POSTGRES_SCHEME


class MigrationSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCAI_", extra="ignore", frozen=True)

    migration_database_url: SecretStr


def alembic_config(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(files("scai") / "migrations"))
    config.set_main_option("file_template", "%%(rev)s_%%(slug)s")
    config.attributes["database_url"] = url
    return config


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="scai-migrate", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="action")
    up = sub.add_parser("upgrade")
    up.add_argument("revision", nargs="?", default="head")
    up.add_argument("--sql", action="store_true", help="print SQL instead of executing it")
    down = sub.add_parser("downgrade")
    down.add_argument("revision")
    sub.add_parser("current")
    sub.add_parser("history")
    sub.add_parser("heads")
    rev = sub.add_parser("revision")
    rev.add_argument("-m", "--message", required=True)
    rev.add_argument("--rev-id", required=True, help="zero-padded sequence, e.g. 0002")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logging.getLogger("alembic").setLevel(logging.INFO)

    url = MigrationSettings().migration_database_url.get_secret_value()
    if not url.startswith(POSTGRES_SCHEME):
        raise SystemExit(f"SCAI_MIGRATION_DATABASE_URL must start with {POSTGRES_SCHEME}")
    config = alembic_config(url)
    match args.action:
        case None | "upgrade":
            command.upgrade(
                config, getattr(args, "revision", "head"), sql=getattr(args, "sql", False)
            )
        case "downgrade":
            command.downgrade(config, args.revision)
        case "current":
            command.current(config, verbose=True)
        case "history":
            command.history(config, verbose=True)
        case "heads":
            command.heads(config)
        case "revision":
            command.revision(config, message=args.message, rev_id=args.rev_id)


if __name__ == "__main__":
    main()
