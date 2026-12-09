"""Source tagging for prompts, and checking the model's citations against the sources."""

import html
import re
from dataclasses import dataclass, field

_CITATION = re.compile(r"\s*\[(S\d+(?:\s*,\s*S\d+)*)\]")
_TAG = re.compile(r"</?\s*source\b[^>]*>?", re.IGNORECASE)


@dataclass(frozen=True)
class Source:
    id: str
    path: str
    start_line: int
    end_line: int
    content: str
    symbol: str | None = None


@dataclass
class CitationCheck:
    answer: str
    citations: list[Source] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        return bool(self.answer.strip()) and bool(self.citations)


def render_sources(sources: list[Source]) -> str:
    """Each source in its own tag. Tags inside the code are escaped, so a file cannot end
    its source early or pretend to be another source."""
    parts = []
    for source in sources:
        content = _TAG.sub(lambda match: html.escape(match.group()), source.content)
        path = html.escape(source.path, quote=True)
        parts.append(
            f'<source id="{source.id}" path="{path}" lines="{source.start_line}-{source.end_line}">'
            f"\n{content}\n</source>"
        )
    return "\n\n".join(parts)


def verify_citations(answer: str, sources: list[Source]) -> CitationCheck:
    """Keep citations that name a given source; remove the others from the text."""
    known = {source.id: source for source in sources}
    cited: dict[str, Source] = {}
    removed: list[str] = []

    def replace(match: re.Match[str]) -> str:
        ids = [part.strip() for part in match.group(1).split(",")]
        valid = [i for i in ids if i in known]
        removed.extend(i for i in ids if i not in known and i not in removed)
        for i in valid:
            cited.setdefault(i, known[i])
        if not valid:
            return ""
        leading = match.group(0)[: len(match.group(0)) - len(match.group(0).lstrip())]
        return f"{leading}[{', '.join(valid)}]"

    cleaned = _CITATION.sub(replace, answer)
    ordered = sorted(cited.values(), key=lambda source: int(source.id[1:]))
    return CitationCheck(cleaned, ordered, removed)
