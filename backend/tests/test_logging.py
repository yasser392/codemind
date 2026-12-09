import json
import logging
import sys

import pytest

from app.logging_config import JsonFormatter, redact

# Built at runtime so that secret scanners do not flag this file.
FAKE = "a1B2c3D4" * 5


@pytest.mark.parametrize(
    "key", ["sk-" + FAKE, "sk-ant-api03-" + FAKE, "gsk_" + FAKE, "AIza" + FAKE, "ghp_" + FAKE]
)
def test_known_key_shapes_are_redacted(key: str) -> None:
    assert FAKE not in redact(f"calling provider with {key} now")


@pytest.mark.parametrize(
    "text",
    [
        "X-LLM-Key: custom-value-123",
        "{'x-llm-key': 'custom-value-123'}",
        "(b'x-api-key', b'custom-value-123')".replace("b'", "'"),
        "Authorization: Bearer custom-value-123",
        "https://host/path?api_key=custom-value-123",
    ],
)
def test_labelled_values_are_redacted(text: str) -> None:
    assert "custom-value-123" not in redact(text)


def test_ordinary_text_is_unchanged() -> None:
    text = "parsed 12 files in src/task-sk-runner.py"
    assert redact(text) == text


def test_tracebacks_are_redacted() -> None:
    try:
        raise ValueError("bad key sk-" + FAKE)
    except ValueError:
        record = logging.LogRecord("t", logging.ERROR, "f", 1, "failed", (), sys.exc_info())
    output = json.loads(JsonFormatter().format(record))
    assert output["message"] == "failed"
    assert "ValueError" in output["exception"]
    assert FAKE not in output["exception"]
