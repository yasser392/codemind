from dataclasses import dataclass
from typing import Literal

Severity = Literal["high", "medium", "low"]
# "tool_confirmed": an established tool reported it. "potential": a CodeMind heuristic.
Label = Literal["tool_confirmed", "potential"]


@dataclass(frozen=True)
class Finding:
    tool: str
    rule: str
    severity: Severity
    label: Label
    message: str
    path: str
    line: int
    end_line: int | None = None
