import unittest

from config import ConfigurationError, Settings, validate_settings


def valid_settings(**overrides):
    values = dict(
        database_url="postgresql+psycopg2://user:pass@localhost:5432/test",
        redis_url="redis://127.0.0.1:6379/0",
        jwt_secret="test-jwt-secret-that-is-at-least-32-chars",
        kiosk_shared_secret=None,
        session_secret=None,
        require_kiosk_auth=False,
        local_only_llm=True,
        cors_origins=("http://localhost:5173",),
        hospital_id=1,
        llm_provider="ollama",
    )
    values.update(overrides)
    return Settings(**values)


class ConfigurationValidationTests(unittest.TestCase):
    def test_valid_local_only_settings_pass(self):
        result = validate_settings(valid_settings())
        self.assertEqual(result.llm_provider, "ollama")

    def test_missing_database_url_and_jwt_secret_fail(self):
        with self.assertRaises(ConfigurationError) as ctx:
            validate_settings(valid_settings(database_url=None, jwt_secret=None))
        self.assertIn("DATABASE_URL", str(ctx.exception))
        self.assertIn("JWT_SECRET", str(ctx.exception))

    def test_short_jwt_secret_is_rejected(self):
        with self.assertRaises(ConfigurationError) as ctx:
            validate_settings(valid_settings(jwt_secret="too-short"))
        self.assertIn("at least 32", str(ctx.exception))

    def test_short_session_secret_is_rejected_when_configured(self):
        with self.assertRaises(ConfigurationError) as ctx:
            validate_settings(valid_settings(session_secret="short"))
        self.assertIn("SESSION_SECRET", str(ctx.exception))

    def test_local_only_rejects_external_provider(self):
        with self.assertRaises(ConfigurationError) as ctx:
            validate_settings(valid_settings(llm_provider="gemini", local_only_llm=True))
        self.assertIn("external", str(ctx.exception))

    def test_external_provider_allowed_when_explicitly_disabled_local_only(self):
        result = validate_settings(valid_settings(llm_provider="gemini", local_only_llm=False))
        self.assertEqual(result.llm_provider, "gemini")

    def test_kiosk_auth_requires_shared_secret(self):
        with self.assertRaises(ConfigurationError) as ctx:
            validate_settings(valid_settings(require_kiosk_auth=True, kiosk_shared_secret=None))
        self.assertIn("KIOSK_SHARED_SECRET", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
