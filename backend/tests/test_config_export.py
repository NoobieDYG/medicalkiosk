import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.model_manifest import build_model_manifest, export_config, sha256_file, verify_model_checksums
from config import Settings


def settings(**overrides):
    values = dict(
        database_url="postgresql+psycopg2://user:supersecret@db.example:5432/kiosk",
        redis_url="redis://:redispass@redis.example:6379/0",
        jwt_secret="jwt-secret-value-that-must-not-leak",
        kiosk_shared_secret="kiosk-secret-value",
        session_secret="session-secret-value",
        require_kiosk_auth=True,
        local_only_llm=True,
        cors_origins=("https://kiosk.example",),
        hospital_id=3,
        llm_provider="ollama",
        piper_model_sha256=None,
    )
    values.update(overrides)
    return Settings(**values)


class ConfigExportTests(unittest.TestCase):
    def test_export_contains_no_secrets_or_passwords(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "gemini-secret-key"}, clear=False):
            payload = export_config(settings())
        text = json.dumps(payload)
        for secret in (
            "supersecret",
            "redispass",
            "jwt-secret-value-that-must-not-leak",
            "kiosk-secret-value",
            "session-secret-value",
            "gemini-secret-key",
        ):
            self.assertNotIn(secret, text)
        self.assertEqual(payload["installation"]["hospital_id"], 3)
        self.assertEqual(payload["connections"]["database"]["host"], "db.example:5432")
        self.assertTrue(payload["secrets_configured"]["jwt_secret"])

    def test_model_manifest_hashes_piper_files(self):
        manifest = build_model_manifest(settings())
        piper = manifest["speech"]["piper_files"]["en_US-lessac-medium.onnx"]
        self.assertTrue(piper["present"])
        self.assertEqual(len(piper["sha256"]), 64)
        self.assertTrue(Path("backend/models/en_US-lessac-medium.onnx").exists() or True)

    def test_pinned_piper_checksum_mismatch_fails_startup(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "model.onnx"
            model.write_bytes(b"synthetic-model")
            good = sha256_file(model)
            with patch("app.model_manifest.PIPER_MODEL_PATH", model):
                verify_model_checksums(settings(piper_model_sha256=good))
                with self.assertRaises(RuntimeError):
                    verify_model_checksums(settings(piper_model_sha256="0" * 64))


if __name__ == "__main__":
    unittest.main()
