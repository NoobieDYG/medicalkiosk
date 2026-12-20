import io
import json
import logging
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.observability import metrics


class ObservabilityTests(unittest.TestCase):
    def setUp(self):
        metrics.reset()

    def test_request_ids_are_echoed_and_generated(self):
        from app.main import app

        client = TestClient(app)
        with patch("app.observability._db_check", return_value={"ok": True}), patch(
            "app.observability._redis_check", return_value={"ok": True}
        ), patch("app.observability._llm_check", return_value={"ok": True}), patch(
            "app.observability._voice_check", return_value={"stt": "available", "tts": "available"}
        ):
            response = client.get("/health", headers={"X-Correlation-ID": "corr-123"})
            generated = client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["X-Request-ID"])
        self.assertEqual(response.headers["X-Correlation-ID"], "corr-123")
        self.assertTrue(generated.headers["X-Request-ID"])
        self.assertEqual(generated.headers["X-Correlation-ID"], generated.headers["X-Request-ID"])

    def test_unsafe_request_id_is_replaced(self):
        from app.main import app

        client = TestClient(app)
        with patch("app.observability._db_check", return_value={"ok": True}), patch(
            "app.observability._redis_check", return_value={"ok": True}
        ), patch("app.observability._llm_check", return_value={"ok": True}), patch(
            "app.observability._voice_check", return_value={}
        ):
            response = client.get("/health", headers={"X-Request-ID": "bad id with spaces"})
        self.assertNotEqual(response.headers["X-Request-ID"], "bad id with spaces")

    def test_request_log_is_structured_and_carries_no_query_or_body(self):
        from app.main import app

        logger = logging.getLogger("app.requests")
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        try:
            with patch("app.observability._db_check", return_value={"ok": True}), patch(
                "app.observability._redis_check", return_value={"ok": True}
            ), patch("app.observability._llm_check", return_value={"ok": True}), patch(
                "app.observability._voice_check", return_value={}
            ):
                client = TestClient(app)
                client.get("/health?phone=5550001111", headers={"X-Request-ID": "req-9"})
        finally:
            logger.removeHandler(handler)

        lines = [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]
        request_lines = [line for line in lines if line.get("event") == "http_request"]
        self.assertEqual(request_lines[-1]["request_id"], "req-9")
        self.assertEqual(request_lines[-1]["route"], "/health")
        self.assertEqual(request_lines[-1]["status"], 200)
        self.assertNotIn("5550001111", stream.getvalue())
        self.assertNotIn("phone", stream.getvalue())

    def test_readiness_fails_when_required_services_unavailable(self):
        from app.main import app

        client = TestClient(app)
        with patch("app.observability._db_check", return_value={"ok": True}), patch(
            "app.observability._redis_check", return_value={"ok": False, "detail": "redis unavailable"}
        ), patch("app.observability._llm_check", return_value={"ok": True}):
            response = client.get("/ready")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "not_ready")

    def test_metrics_output_has_bounded_labels(self):
        from app.main import app

        client = TestClient(app)
        with patch("app.observability._db_check", return_value={"ok": True}), patch(
            "app.observability._redis_check", return_value={"ok": True}
        ), patch("app.observability._llm_check", return_value={"ok": True}), patch(
            "app.observability._voice_check", return_value={}
        ):
            client.get("/health?phone=5550001111")
        response = client.get("/metrics")
        self.assertEqual(response.status_code, 200)
        self.assertIn("kiosk_http_requests_total", response.text)
        self.assertNotIn("5550001111", response.text)
        self.assertNotIn("phone", response.text)

    def test_unhandled_error_returns_500_with_request_id(self):
        from fastapi import FastAPI

        from app.observability import RequestContextMiddleware

        tiny = FastAPI()

        @tiny.get("/boom")
        def boom():
            raise RuntimeError("sensitive detail 5550001111")

        tiny.add_middleware(RequestContextMiddleware)
        client = TestClient(tiny, raise_server_exceptions=False)
        logger = logging.getLogger("app.requests")
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger.addHandler(handler)
        try:
            response = client.get("/boom", headers={"X-Request-ID": "err-1"})
        finally:
            logger.removeHandler(handler)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.headers["X-Request-ID"], "err-1")
        self.assertNotIn("sensitive detail", response.text)
        self.assertNotIn("Traceback", response.text)
        self.assertIn("sensitive detail", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
