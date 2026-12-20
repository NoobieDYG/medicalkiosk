import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from databases.backup import BackupError, create_backup, restore_backup, verify_backup


class BackupRestoreTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.source = self.root / "source.db"
        self.db_url = f"sqlite:///{self.source}"
        import sqlite3

        with sqlite3.connect(self.source) as conn:
            conn.execute("CREATE TABLE patients (id INTEGER PRIMARY KEY, name TEXT)")
            conn.execute("INSERT INTO patients (name) VALUES ('Synthetic One')")
            conn.commit()

    def tearDown(self):
        self.tempdir.cleanup()

    def test_sqlite_backup_and_restore_round_trip_with_checksum(self):
        backup = create_backup(self.db_url, self.root / "backups", now=datetime(2026, 12, 20, tzinfo=timezone.utc))
        manifest = json.loads(backup.with_suffix(backup.suffix + ".manifest.json").read_text())
        self.assertEqual(manifest["format"], "sqlite-copy")
        self.assertEqual(manifest["sha256"], verify_backup(backup)["sha256"])

        # Mutate the live database, then restore the verified backup.
        import sqlite3

        with sqlite3.connect(self.source) as conn:
            conn.execute("DELETE FROM patients")
            conn.commit()
        restore_backup(backup, self.db_url)
        with sqlite3.connect(self.source) as conn:
            names = [row[0] for row in conn.execute("SELECT name FROM patients")]
        self.assertEqual(names, ["Synthetic One"])

    def test_restore_rejects_tampered_backup(self):
        backup = create_backup(self.db_url, self.root / "backups")
        backup.write_bytes(backup.read_bytes() + b"tampered")
        with self.assertRaises(BackupError):
            restore_backup(backup, self.db_url)

    def test_missing_manifest_is_rejected(self):
        backup = create_backup(self.db_url, self.root / "backups")
        backup.with_suffix(backup.suffix + ".manifest.json").unlink()
        with self.assertRaises(BackupError):
            restore_backup(backup, self.db_url)

    def test_postgres_backup_uses_pg_dump_without_password_in_argv(self):
        completed = type("Completed", (), {"returncode": 0, "stderr": ""})()

        def fake_run(command, env=None, capture_output=True, text=True):
            target = Path(command[command.index("--file") + 1])
            target.write_bytes(b"PGDMP synthetic dump")
            return completed

        with patch("databases.backup.subprocess.run", side_effect=fake_run) as run:
            backup = create_backup(
                "postgresql+psycopg2://user:supersecret@db.example:5432/kiosk",
                self.root / "pg",
            )
        command = run.call_args.args[0]
        self.assertEqual(command[0], "pg_dump")
        self.assertIn("--format=custom", command)
        self.assertNotIn("supersecret", " ".join(command))
        self.assertEqual(run.call_args.kwargs["env"]["PGPASSWORD"], "supersecret")
        self.assertEqual(backup.suffix, ".dump")


if __name__ == "__main__":
    unittest.main()
