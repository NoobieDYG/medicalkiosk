"""Database backup/restore helper with checksum manifests.

PostgreSQL backups use ``pg_dump --format=custom`` and restores use
``pg_restore``. SQLite development databases are copied atomically. Every
backup writes a sibling ``.manifest.json`` containing the SHA-256 checksum;
restore refuses to proceed if the checksum does not match.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

from sqlalchemy.engine import make_url


class BackupError(RuntimeError):
    """Raised when backup or restore cannot proceed safely."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _utc_stamp(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")


def _sqlite_path(database_url: str) -> Path:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite":
        raise BackupError("Not a SQLite database URL")
    if not url.database or url.database == ":memory:":
        raise BackupError("In-memory SQLite databases cannot be backed up")
    return Path(url.database)


def _postgres_env(database_url: str) -> tuple[dict[str, str], list[str]]:
    parts = urlsplit(database_url.replace("postgresql+psycopg2://", "postgresql://", 1))
    env = os.environ.copy()
    if parts.password:
        env["PGPASSWORD"] = unquote(parts.password)
    args: list[str] = []
    if parts.hostname:
        args += ["--host", parts.hostname]
    if parts.port:
        args += ["--port", str(parts.port)]
    if parts.username:
        args += ["--username", unquote(parts.username)]
    dbname = parts.path.lstrip("/")
    if dbname:
        args += ["--dbname", dbname]
    return env, args


def _verify_manifest(backup_path: Path) -> dict:
    manifest_path = backup_path.with_suffix(backup_path.suffix + ".manifest.json")
    if not backup_path.exists():
        raise BackupError(f"Backup file not found: {backup_path}")
    if not manifest_path.exists():
        raise BackupError(f"Backup manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text())
    expected = manifest.get("sha256")
    actual = sha256_file(backup_path)
    if not expected or actual != expected:
        raise BackupError("Backup checksum mismatch; refusing to restore")
    return manifest


def create_backup(
    database_url: str,
    output_dir: str | Path,
    *,
    now: datetime | None = None,
    pg_dump_binary: str = "pg_dump",
) -> Path:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    stamp = _utc_stamp(now)
    dialect = make_url(database_url).get_backend_name()

    if dialect == "sqlite":
        source = _sqlite_path(database_url)
        if not source.exists():
            raise BackupError(f"SQLite database not found: {source}")
        target = output / f"medicalkiosk-{stamp}.sqlite3"
        shutil.copy2(source, target)
        fmt = "sqlite-copy"
    elif dialect == "postgresql":
        target = output / f"medicalkiosk-{stamp}.dump"
        env, args = _postgres_env(database_url)
        command = [pg_dump_binary, "--format=custom", "--no-owner", *args, "--file", str(target)]
        result = subprocess.run(command, env=env, capture_output=True, text=True)
        if result.returncode != 0:
            raise BackupError(f"pg_dump failed: {result.stderr.strip()}")
        fmt = "pg_dump_custom"
    else:
        raise BackupError(f"Unsupported database dialect for backup: {dialect}")

    manifest = {
        "format": fmt,
        "dialect": dialect,
        "created_at": (now or datetime.now(timezone.utc)).isoformat(),
        "file": target.name,
        "sha256": sha256_file(target),
        "bytes": target.stat().st_size,
    }
    target.with_suffix(target.suffix + ".manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True)
    )
    return target


def restore_backup(
    backup_path: str | Path,
    database_url: str,
    *,
    pg_restore_binary: str = "pg_restore",
) -> Path:
    backup = Path(backup_path)
    manifest = _verify_manifest(backup)
    dialect = make_url(database_url).get_backend_name()

    if manifest.get("dialect") == "sqlite":
        if dialect != "sqlite":
            raise BackupError("SQLite backup can only be restored into a SQLite database")
        target = _sqlite_path(database_url)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(target.suffix + ".restore-tmp")
        shutil.copy2(backup, temp)
        os.replace(temp, target)
        with sqlite3.connect(target) as conn:
            check = conn.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise BackupError("Restored SQLite database failed integrity check")
        return target

    if manifest.get("dialect") == "postgresql":
        if dialect != "postgresql":
            raise BackupError("PostgreSQL backup can only be restored into PostgreSQL")
        env, args = _postgres_env(database_url)
        command = [
            pg_restore_binary,
            "--clean",
            "--if-exists",
            "--no-owner",
            *args,
            str(backup),
        ]
        result = subprocess.run(command, env=env, capture_output=True, text=True)
        if result.returncode != 0:
            raise BackupError(f"pg_restore failed: {result.stderr.strip()}")
        return backup

    raise BackupError(f"Unsupported backup format: {manifest.get('format')}")


def verify_backup(backup_path: str | Path) -> dict:
    return _verify_manifest(Path(backup_path))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backup and restore the medical kiosk database")
    subcommands = parser.add_subparsers(dest="command", required=True)
    backup_parser = subcommands.add_parser("backup", help="Create a checksummed backup")
    backup_parser.add_argument("--output-dir", default="backups")
    restore_parser = subcommands.add_parser("restore", help="Restore a verified backup")
    restore_parser.add_argument("backup_path")
    verify_parser = subcommands.add_parser("verify", help="Verify a backup checksum")
    verify_parser.add_argument("backup_path")
    args = parser.parse_args(argv)

    if args.command == "verify":
        manifest = verify_backup(args.backup_path)
        print(f"OK: {args.backup_path} ({manifest['format']}, sha256={manifest['sha256']})")
        return 0

    from config import settings

    if not settings.database_url:
        raise SystemExit("DATABASE_URL is required")

    if args.command == "backup":
        target = create_backup(settings.database_url, args.output_dir)
        print(f"Backup created: {target}")
    else:
        target = restore_backup(args.backup_path, settings.database_url)
        print(f"Restored into: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
