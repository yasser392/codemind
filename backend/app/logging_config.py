"""JSON logging with API key redaction."""

import json
import logging
import re
from datetime import UTC, datetime

REDACTED = "[REDACTED]"

_KEY_PATTERNS = [
    # Known provider key shapes: OpenAI/Anthropic, Groq, Google, GitHub.
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bgsk_[A-Za-z0-9]{8,}"),
    re.compile(r"\bAIza[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{16,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}"),
]
_LABELLED = re.compile(
    r"(?i)((?:x-llm-key|x-api-key|x-goog-api-key|api[_-]?key|authorization)"
    r"[\"']?\s*[:=,]\s*[\"']?(?:bearer\s+)?)([^\s\"',;)}\]]+)"
)
_BEARER = re.compile(r"(?i)(\bbearer\s+)([^\s\"',;)}\]]+)")


def redact(text: str) -> str:
    for pattern in _KEY_PATTERNS:
        text = pattern.sub(REDACTED, text)
    text = _LABELLED.sub(rf"\1{REDACTED}", text)
    return _BEARER.sub(rf"\1{REDACTED}", text)


class JsonFormatter(logging.Formatter):
    """Redaction happens here, on the final text, so tracebacks are covered too."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        if record.exc_info:
            entry["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    # Uvicorn installs its own handlers, which would bypass redaction.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    # httpx logs full request URLs at INFO level.
    logging.getLogger("httpx").setLevel(logging.WARNING)
