import unittest
from unittest.mock import patch

from llm.errors import LLMProviderError
from triage.agent import detect_emergency
from triage.prompts import (
    analyze_patient_turn,
    answer_patient_question,
    generate_ai_impression,
)


class PromptGatewayTests(unittest.TestCase):
    def test_turn_analysis_uses_gateway_structured_completion(self):
        structured = {
            "patient_updates": {"name": None, "age": 42, "gender": None, "phone": None},
            "symptom_updates": {"symptom": "headache", "body_part": "head", "duration": None, "severity": None},
            "doctor_selection_number": None,
            "doctor_selection_name": None,
            "wants_doctor_change": False,
            "wants_finalize": False,
            "question": None,
            "question_type": None,
            "needs_urgent_attention": False,
        }
        with patch("triage.prompts.complete_structured", return_value=structured) as complete:
            result = analyze_patient_turn("I am 42 with a headache", {"stage": "collecting_symptoms"})

        complete.assert_called_once()
        self.assertEqual(result["patient_updates"]["age"], 42)
        self.assertEqual(result["symptom_updates"]["symptom"], "headache")

    def test_turn_analysis_propagates_provider_errors_for_deterministic_fallback(self):
        with patch("triage.prompts.complete_structured", side_effect=LLMProviderError("provider down")):
            with self.assertRaises(LLMProviderError):
                analyze_patient_turn("I have a headache", {"stage": "collecting_symptoms"})

    def test_question_answer_uses_gateway_text_completion(self):
        with patch("triage.prompts.complete_text", return_value="The front desk can confirm hospital hours.") as complete:
            answer = answer_patient_question("What are visiting hours?", {"stage": "greeting"})

        complete.assert_called_once()
        self.assertIn("front desk", answer)

    def test_impression_uses_gateway_text_completion(self):
        with patch("triage.prompts.complete_text", return_value="Note. For doctor review only - not a diagnosis.") as complete:
            answer = generate_ai_impression({"symptom": "cough", "duration": "two days"})

        complete.assert_called_once()
        self.assertIn("not a diagnosis", answer)


class EmergencyDetectionTests(unittest.TestCase):
    def test_emergency_patterns_are_detected_deterministically(self):
        self.assertTrue(detect_emergency("I have chest pain and cannot breathe"))
        self.assertTrue(detect_emergency("My speech is slurred"))

    def test_normal_symptoms_are_not_flagged_as_emergency(self):
        self.assertFalse(detect_emergency("I have had a mild headache for two days"))


if __name__ == "__main__":
    unittest.main()
