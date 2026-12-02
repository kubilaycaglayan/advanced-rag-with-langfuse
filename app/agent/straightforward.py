"""Question wording heuristic for small, direct fact requests."""
from __future__ import annotations

import re


_COMPLEX_WORDING = re.compile(
    r"\b(?:why|relationship|related|between|compare|comparison|sequence|summar(?:y|ize)|"
    r"list|all|describe|explain|what happened|how did|how was|who helped|and then|"
    r"as well as|versus)\b",
    re.I,
)
_SINGLE_FACT_START = re.compile(
    r"^(?:who|what|when|where|which|is|are|does|do|did|can|how many|how much)\b",
    re.I,
)


def is_straightforward_question(question: str) -> bool:
    """Return true only for short, single-part factual questions by wording.

    This intentionally favors false negatives over applying a low investigation
    floor to narrative, multi-part, causal, relational, or list questions.
    """
    text = " ".join(str(question or "").split()).strip()
    if not text or len(text.split()) > 25 or text.count("?") > 1:
        return False
    if not _SINGLE_FACT_START.search(text):
        return False
    if _COMPLEX_WORDING.search(text) or re.search(r"\b(?:and|or)\b", text, re.I):
        return False
    # Multiple interrogative heads usually mean the question asks for more than
    # one fact (for example, "who ... and where ...?").
    heads = re.findall(r"\b(?:who|what|when|where|which|why|how)\b", text, re.I)
    if len(heads) > 1:
        return False
    return True
