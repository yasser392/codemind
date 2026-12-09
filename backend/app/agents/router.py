"""Rule-based intent routing in English and French. Costs no LLM call."""

import re

from app.retrieval.text import fold

Intent = str  # explain_code | architecture | dependencies | issues | docs

# Checked in order; the first match wins. Patterns run on lowercase text without accents.
_RULES: list[tuple[Intent, list[str]]] = [
    (
        "docs",
        [
            r"\breadme\b",
            r"\bwrite (the |a |some )?(doc|documentation)",
            r"\bdocument (this|the)\b",
            r"\bgenerate (the |a )?(doc|documentation)",
            r"\bredige",
            r"\bgenere(r)? (la |une )?doc",
            r"\becri(s|re) (la |une )?doc",
        ],
    ),
    (
        "issues",
        [
            r"\bbugs?\b",
            r"\bissues?\b",
            r"\bvulnerab",
            r"\bsecurity\b",
            r"\binsecure\b",
            r"\bsmells?\b",
            r"\bwhat could go wrong\b",
            r"\bproblemes?\b",
            r"\bfailles?\b",
            r"\bsecurite\b",
            r"\bbogues?\b",
            r"\bdefauts?\b",
        ],
    ),
    (
        "dependencies",
        [
            r"\bwhat (happens|breaks|would break) if\b",
            r"\bif i (change|modify|remove|delete|rename)\b",
            r"\bwho (uses|calls|imports|depends)\b",
            r"\bwhat (uses|calls|imports|depends on)\b",
            r"\bdepends? on\b",
            r"\bdependen",
            r"\bimpact\b",
            r"\bcallers?\b",
            r"\bqui (utilise|appelle|importe|depend)\b",
            r"\bsi je (change|modifie|supprime|renomme)\b",
            r"\bdepend(ent)? de\b",
            r"\bimpact\b",
        ],
    ),
    (
        "architecture",
        [
            r"\barchitecture\b",
            r"\boverview\b",
            r"\bstructure\b",
            r"\bhow is (the|this) (project|repo|repository|code(base)?) "
            r"(organized|structured|laid out)\b",
            r"\b(main|key) (components|modules|parts)\b",
            r"\bhigh[- ]level\b",
            r"\bentry points?\b",
            r"\bvue d'ensemble\b",
            r"\borganise",
            r"\bcomposants? principaux\b",
            r"\bmodules? principaux\b",
            r"\bpoints? d'entree\b",
        ],
    ),
]

_FRENCH_WORDS = set(
    [
        "le",
        "la",
        "les",
        "un",
        "une",
        "des",
        "du",
        "de",
        "est",
        "sont",
        "comment",
        "pourquoi",
        "quel",
        "quelle",
        "quels",
        "quelles",
        "ou",
        "où",
        "que",
        "qui",
        "fait",
        "fonction",
        "classe",
        "fichier",
        "dans",
        "pour",
        "avec",
        "sur",
        "cette",
        "ce",
        "ces",
        "explique",
        "est-ce",
        "y",
        "a-t-il",
    ]
)


def route(question: str) -> Intent:
    text = fold(question)
    for intent, patterns in _RULES:
        if any(re.search(pattern, text) for pattern in patterns):
            return intent
    return "explain_code"


def detect_language(question: str) -> str:
    """'fr' when the question reads as French, else 'en'."""
    words = re.findall(r"[a-zA-Zàâçéèêëîïôûùüÿœ'-]+", question.lower())
    if any(ch in question.lower() for ch in "àâçéèêëîïôûùœ"):
        return "fr"
    french = sum(word in _FRENCH_WORDS for word in words)
    return "fr" if french >= 2 or (len(words) <= 3 and french >= 1 and len(words) > 1) else "en"
