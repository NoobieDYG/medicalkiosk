"""Lightweight, dependency-free database migration runner.

Migrations are Python modules under ``databases/migrations`` ordered by
revision. Each module exposes ``revision``, ``down_revision``, ``name`` and an
``upgrade(connection)`` function. Applied revisions are tracked in the
``schema_migrations`` table.
"""

from __future__ import annotations

import argparse
import importlib.util
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import inspect, text

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
MIGRATIONS_TABLE = "schema_migrations"


class MigrationError(RuntimeError):
    """Raised when migration state or history is invalid."""


@dataclass(frozen=True)
class Migration:
    revision: str
    down_revision: str | None
    name: str
    upgrade: callable


def load_migrations(directory: Path | None = None) -> list[Migration]:
    directory = directory or MIGRATIONS_DIR
    migrations: list[Migration] = []
    seen: set[str] = set()
    previous: str | None = None

    files = sorted(path for path in directory.glob("*.py") if path.name[:1].isdigit())
    for path in files:
        spec = importlib.util.spec_from_file_location(f"medicalkiosk_migration_{path.stem}", path)
        if spec is None or spec.loader is None:
            raise MigrationError(f"Cannot load migration file: {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        revision = getattr(module, "revision", None)
        down_revision = getattr(module, "down_revision", None)
        name = getattr(module, "name", path.stem)
        upgrade = getattr(module, "upgrade", None)
        if not revision or not callable(upgrade):
            raise MigrationError(f"Migration {path.name} must define revision and upgrade(connection)")
        if revision in seen:
            raise MigrationError(f"Duplicate migration revision: {revision}")
        if previous is None and down_revision is not None:
            raise MigrationError(f"First migration {revision} must have down_revision=None")
        if previous is not None and down_revision != previous:
            raise MigrationError(
                f"Migration {revision} has down_revision={down_revision!r}, expected {previous!r}"
            )

        seen.add(revision)
        migrations.append(Migration(revision=revision, down_revision=down_revision, name=name, upgrade=upgrade))
        previous = revision

    if not migrations:
        raise MigrationError(f"No migration files found in {directory}")
    return migrations


def ensure_migrations_table(connection) -> None:
    connection.execute(
        text(
            f"CREATE TABLE IF NOT EXISTS {MIGRATIONS_TABLE} ("
            "revision VARCHAR(32) PRIMARY KEY, "
            "name VARCHAR(255) NOT NULL, "
            "applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
    )


def applied_revisions(connection) -> set[str]:
    if not inspect(connection).has_table(MIGRATIONS_TABLE):
        return set()
    rows = connection.execute(text(f"SELECT revision FROM {MIGRATIONS_TABLE} ORDER BY revision")).fetchall()
    return {row[0] for row in rows}


def apply_migrations(connection, migrations: list[Migration] | None = None) -> list[str]:
    """Apply all pending migrations in revision order and return new revisions."""
    migrations = migrations or load_migrations()
    ensure_migrations_table(connection)
    applied = applied_revisions(connection)
    newly_applied: list[str] = []

    existing_tables = set(inspect(connection).get_table_names())
    app_tables = existing_tables - {MIGRATIONS_TABLE}
    if not applied and app_tables:
        raise MigrationError(
            "Existing database schema found without migration history. "
            "For a development database created by create_all matching the baseline, run "
            "`python -m databases.migrate stamp 0001` and then `upgrade`; otherwise recreate the database."
        )

    for migration in migrations:
        if migration.revision in applied:
            continue
        if migration.down_revision is not None and migration.down_revision not in applied:
            raise MigrationError(
                f"Migration {migration.revision} requires revision {migration.down_revision} first"
            )

        migration.upgrade(connection)
        connection.execute(
            text(f"INSERT INTO {MIGRATIONS_TABLE} (revision, name) VALUES (:revision, :name)"),
            {"revision": migration.revision, "name": migration.name},
        )
        applied.add(migration.revision)
        newly_applied.append(migration.revision)

    return newly_applied


def stamp(connection, revision: str, migrations: list[Migration] | None = None) -> bool:
    """Mark an existing schema as already at ``revision`` without running it."""
    migrations = migrations or load_migrations()
    by_revision = {migration.revision: migration for migration in migrations}
    if revision not in by_revision:
        raise MigrationError(f"Unknown migration revision: {revision}")
    ensure_migrations_table(connection)
    if revision in applied_revisions(connection):
        return False
    migration = by_revision[revision]
    connection.execute(
        text(f"INSERT INTO {MIGRATIONS_TABLE} (revision, name) VALUES (:revision, :name)"),
        {"revision": migration.revision, "name": f"{migration.name} (stamped)"},
    )
    return True


def status(connection, migrations: list[Migration] | None = None) -> tuple[set[str], list[str]]:
    migrations = migrations or load_migrations()
    applied = applied_revisions(connection)
    pending = [migration.revision for migration in migrations if migration.revision not in applied]
    return applied, pending


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage medical kiosk database migrations")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("upgrade", help="Apply all pending migrations")
    subcommands.add_parser("status", help="Show applied and pending migrations")
    stamp_parser = subcommands.add_parser("stamp", help="Mark an existing database as at a revision")
    stamp_parser.add_argument("revision")
    args = parser.parse_args(argv)

    from databases.db import engine

    if args.command == "upgrade":
        with engine.begin() as connection:
            applied = apply_migrations(connection)
        if applied:
            print("Applied migrations: " + ", ".join(applied))
        else:
            print("Database is already up to date.")
    elif args.command == "status":
        with engine.begin() as connection:
            applied, pending = status(connection)
        print("Applied: " + (", ".join(sorted(applied)) or "none"))
        print("Pending: " + (", ".join(pending) or "none"))
    elif args.command == "stamp":
        with engine.begin() as connection:
            changed = stamp(connection, args.revision)
        print(f"Stamped {args.revision}." if changed else f"Revision {args.revision} was already recorded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
