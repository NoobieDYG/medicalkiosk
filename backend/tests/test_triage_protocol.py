import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from triage import session as session_store
from triage.protocol import API_VERSION
from triage.router import router
from triage.stages import TriageStage
from triage.ws_router import router as ws_router


def route_paths(api_router):
    return {getattr(route, "path", None) for route in api_router.routes}


class TriageProtocolTests(unittest.TestCase):
    def setUp(self):
        session_store._redis_available = False
        session_store._memory_sessions.clear()

    def tearDown(self):
        session_store._memory_sessions.clear()
        session_store._redis_available = None

    def test_versioned_routes_exist_and_unversioned_aliases_are_gone(self):
        paths = route_paths(router)
        self.assertIn("/api/v1/triage/start", paths)
        self.assertIn("/api/v1/triage/message", paths)
        self.assertIn("/api/v1/triage/end", paths)
        self.assertIn("/api/v1/triage/session/end", paths)
        self.assertIn("/api/v1/triage/ws/kiosk/{hospital_id}/{kiosk_id}", route_paths(ws_router))
        self.assertFalse(any(path.startswith("/triage/") for path in paths))
        self.assertFalse(any(path.startswith("/ws/") for path in route_paths(ws_router)))

    def test_start_and_message_responses_are_versioned_and_emergency_flagged(self):
        from app.main import app

        client = TestClient(app)
        start = client.post("/api/v1/triage/start")
        self.assertEqual(start.status_code, 200)
        body = start.json()
        self.assertEqual(body["api_version"], API_VERSION)

        session_id = body["session_id"]
        with patch("triage.logic.understand_turn") as understand:
            emergency = client.post(
                "/api/v1/triage/message",
                json={"session_id": session_id, "message": "I have chest pain and cannot breathe"},
            )
            understand.assert_not_called()
        self.assertEqual(emergency.status_code, 200)
        payload = emergency.json()
        self.assertEqual(payload["stage"], TriageStage.EMERGENCY_ESCALATION.value)
        self.assertTrue(payload["emergency"])
        self.assertTrue(payload["staff_handoff"])
        self.assertIn("alert the nearest hospital staff", payload["reply"])

    def test_session_end_clears_state_and_unknown_message_is_validated(self):
        from app.main import app

        client = TestClient(app)
        start = client.post("/api/v1/triage/start").json()
        session_id = start["session_id"]
        ended = client.post("/api/v1/triage/session/end", json={"session_id": session_id})
        self.assertEqual(ended.status_code, 200)
        self.assertTrue(ended.json()["closed"])
        missing = client.post("/api/v1/triage/message", json={"session_id": session_id, "message": "hello"})
        self.assertEqual(missing.status_code, 404)
        too_long = client.post("/api/v1/triage/message", json={"session_id": session_id, "message": "x" * 2001})
        self.assertEqual(too_long.status_code, 422)

    def test_websocket_v1_handshake_and_emergency_event(self):
        from app.main import app

        client = TestClient(app)
        with patch("triage.ws_router.synthesize_speech", return_value=b"RIFF"), patch(
            "triage.ws_router.transcribe_audio", return_value="hello"
        ):
            with client.websocket_connect("/api/v1/triage/ws/kiosk/1/1") as ws:
                greeting = ws.receive_json()
                self.assertEqual(greeting["api_version"], API_VERSION)
                self.assertEqual(greeting["type"], "assistant_text")
                self.assertEqual(greeting["stage"], TriageStage.GREETING.value)
                self.assertTrue(greeting["session_id"])
                self.assertEqual(ws.receive()["bytes"], b"RIFF")

                ws.send_json({"api_version": "v1", "type": "message", "text": "I cannot breathe"})
                first = ws.receive_json()
                second = ws.receive_json()
                self.assertEqual(first["type"], "assistant_text")
                self.assertEqual(second["type"], "emergency_escalation")
                self.assertEqual(second["api_version"], API_VERSION)
                self.assertEqual(second["stage"], TriageStage.EMERGENCY_ESCALATION.value)
                self.assertTrue(second["title"])

                ws.send_json({"api_version": "v9", "type": "message", "text": "hi"})
                error = ws.receive_json()
                self.assertEqual(error["type"], "error")

    def test_websocket_rejects_unknown_hospital(self):
        from app.main import app

        client = TestClient(app)
        with self.assertRaises(Exception) as ctx:
            with client.websocket_connect("/api/v1/triage/ws/kiosk/99/1"):
                pass
        self.assertTrue(ctx.exception is not None)


if __name__ == "__main__":
    unittest.main()
