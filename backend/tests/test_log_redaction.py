import io
import logging
import unittest

from log_redaction import REDACTED, RedactingFilter, install_log_redaction, redact_text


class LogRedactionTests(unittest.TestCase):
    def test_redacts_phone_email_and_tokens(self):
        text = (
            "patient phone 555-000-1111 email person@example.test "
            "Authorization: Bearer abcdef123456 token=supersecret"
        )
        redacted = redact_text(text)
        self.assertNotIn("555-000-1111", redacted)
        self.assertNotIn("person@example.test", redacted)
        self.assertNotIn("abcdef123456", redacted)
        self.assertNotIn("supersecret", redacted)
        self.assertIn(REDACTED, redacted)

    def test_redacts_json_phi_fields(self):
        redacted = redact_text('{"name": "Synthetic Person", "phone": "5550001111", "token_number": 4}')
        self.assertNotIn("Synthetic Person", redacted)
        self.assertNotIn("5550001111", redacted)
        # Non-PHI field names containing token_number remain readable.
        self.assertIn("token_number", redacted)

    def test_filter_redacts_record_args_and_exceptions_without_mutating_caller(self):
        logger = logging.getLogger("test_redaction_logger")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.addFilter(RedactingFilter())
        logger.addHandler(handler)
        try:
            phone = "5550001111"
            logger.info("caller phone %s", phone)
            self.assertEqual(phone, "5550001111")
            try:
                raise RuntimeError("leaked person@example.test")
            except RuntimeError:
                logger.exception("failed for 555-000-2222")
        finally:
            logger.removeHandler(handler)

        output = stream.getvalue()
        self.assertNotIn("5550001111", output)
        self.assertNotIn("555-000-2222", output)
        self.assertNotIn("person@example.test", output)
        self.assertIn(REDACTED, output)

    def test_install_log_redaction_is_idempotent(self):
        logger = logging.getLogger("test_install_redaction")
        install_log_redaction(logger)
        install_log_redaction(logger)
        self.assertEqual(sum(isinstance(f, RedactingFilter) for f in logger.filters), 1)


if __name__ == "__main__":
    unittest.main()
