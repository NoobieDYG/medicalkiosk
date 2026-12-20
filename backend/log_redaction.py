"""Best-effort PHI/secret redaction for application logs."""

from __future__ import annotations

import logging
import re
import traceback
from typing import Any

REDACTED = "[REDACTED]"

JSON_PHI_FIELD_PATTERN = re.compile(
    r"(?i)([\"']?(?:name|phone|email|address|symptom|symptoms|symptom_summary|"
    r"ai_impression|diagnosis|prescription|follow_ups|password|token|secret|"
    r"session_token|access_token)[\"']?\s*[:=]\s*)([\"'])(.*?)\2"
)
BEARER_PATTERN = re.compile(r"(?i)\b(bearer)\s+([A-Za-z0-9._~+/=-]{8,})")
SECRET_VALUE_PATTERN = re.compile(
    r"(?i)\b(password|passwd|secret|api[_-]?key|token|session_token|access_token|authorization)\b"
    r"(\s*[:=]\s*)([\"']?)([^'\"\s,;}&]+)\3"
)
EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_PATTERN = re.compile(r"(?<!\w)(?:\+?\d[\s().-]?){9,15}\d(?!\w)")


def redact_text(value: str) -> str:
    if not isinstance(value, str) or not value:
        return value

    value = JSON_PHI_FIELD_PATTERN.sub(
        lambda match: f"{match.group(1)}{match.group(2)}{REDACTED}{match.group(2)}",
        value,
    )
    value = BEARER_PATTERN.sub(lambda match: f"{match.group(1)} {REDACTED}", value)
    value = SECRET_VALUE_PATTERN.sub(
        lambda match: f"{match.group(1)}{match.group(2)}{match.group(3)}{REDACTED}{match.group(3)}",
        value,
    )
    value = EMAIL_PATTERN.sub(REDACTED, value)
    value = PHONE_PATTERN.sub(REDACTED, value)
    return value


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, tuple):
        return tuple(_redact_value(item) for item in value)
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _redact_value(item) for key, item in value.items()}
    return value


class RedactingFilter(logging.Filter):
    """Redacts message arguments and exception tracebacks on log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if record.args:
            record.args = _redact_value(record.args)
        if record.exc_info and not record.exc_text:
            record.exc_text = redact_text("".join(traceback.format_exception(*record.exc_info)))
            record.exc_info = None
        if record.stack_info:
            record.stack_info = redact_text(record.stack_info)
        return True


def install_log_redaction(logger: logging.Logger | None = None) -> None:
    """Attach the redaction filter to existing loggers and handlers idempotently."""
    if logger is not None:
        targets = [logger]
    else:
        targets = [logging.getLogger()]
        targets.extend(
            item for item in logging.root.manager.loggerDict.values() if isinstance(item, logging.Logger)
        )

    for target in targets:
        if not any(isinstance(existing, RedactingFilter) for existing in target.filters):
            target.addFilter(RedactingFilter())
        for handler in target.handlers:
            if not any(isinstance(existing, RedactingFilter) for existing in handler.filters):
                handler.addFilter(RedactingFilter())
