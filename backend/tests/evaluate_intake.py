"""Measure baseline local extraction and phrase coverage on synthetic inputs."""

import json
import statistics
from pathlib import Path
from time import perf_counter

from triage.agent import fallback_turn_analysis, fallback_question_answer


def evaluate() -> dict:
    cases = json.loads((Path(__file__).parent / "fixtures/intake_evaluation.json").read_text())
    timings = []
    misses = []
    false_alerts = []
    matches = 0
    for case in cases:
        started = perf_counter()
        result = fallback_turn_analysis(case["text"], {"patient_data": {}, "symptom_data": {}})
        timings.append((perf_counter() - started) * 1000)
        if case["urgent"] and not result["needs_urgent_attention"]:
            misses.append(case["intent"])
        if not case["urgent"] and result["needs_urgent_attention"]:
            false_alerts.append(case["intent"])
        if "symptom" in case:
            matches += result["symptom_updates"]["symptom"] == case["symptom"]
    return {
        "cases": len(cases),
        "symptom_extraction_matches": matches,
        "symptom_extraction_cases": sum("symptom" in case for case in cases),
        "emergency_cases": sum(case["urgent"] for case in cases),
        "emergency_misses": misses,
        "false_alerts": false_alerts,
        "median_local_analysis_ms": round(statistics.median(timings), 3),
        "treatment_question_reply": fallback_question_answer("What medicine should I take?"),
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
