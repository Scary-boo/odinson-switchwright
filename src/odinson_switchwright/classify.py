"""Cheap, deterministic task classification. Callers can always override it."""
from __future__ import annotations

import re

from .models import TaskProfile, clamp

_KIND_WORDS = (
    ("security", r"\b(security|vulnerab|exploit|auth(?:entication|orization)?|secret|credential|injection|threat)\b"),
    ("debugging", r"\b(debug|traceback|stack ?trace|crash|exception|bug|fails?|failing|error)\b"),
    ("architecture", r"\b(architect|design|trade-?off|schema|interface|module boundaries)\b"),
    ("review", r"\b(review|audit|critique|challenge|verify)\b"),
    ("coding", r"\b(implement|write (?:a )?(?:function|class|script|test)|refactor|code|patch|unit test)\b"),
    ("research", r"\b(research|compare|survey|investigate|find (?:out|sources)|literature|license)\b"),
    ("planning", r"\b(plan|roadmap|break down|decompose|prioriti[sz]e)\b"),
    ("summarize", r"\b(summari[sz]e|tl;?dr|digest|condense)\b"),
    ("routine", r"\b(rename|format|list|convert|extract|reformat|boilerplate)\b"),
)
_HARD = r"\b(distributed|concurren|race condition|cryptograph|formal|prove|optimi[sz]e|migrat|multi-?step|end-to-end)\b"
_CRITICAL = r"\b(production|critical|irreversible|delete|publish|payment|security|release)\b"


def classify(text: str, *, kind: str | None = None, complexity: float | None = None,
             importance: float | None = None) -> TaskProfile:
    low = text.lower()
    k = kind
    if k is None:
        k = "general"
        for name, pat in _KIND_WORDS:
            if re.search(pat, low):
                k = name
                break
    words = len(text.split())
    c = 0.25 + min(0.3, words / 400.0)
    if re.search(_HARD, low):
        c += 0.25
    if k in ("architecture", "security", "debugging"):
        c += 0.1
    if k in ("routine", "summarize"):
        c -= 0.15
    imp = 0.5
    if re.search(_CRITICAL, low):
        imp += 0.3
    if k in ("routine", "summarize"):
        imp -= 0.15
    return TaskProfile(k,
                       clamp(complexity if complexity is not None else c),
                       clamp(importance if importance is not None else imp),
                       # logs and code have long "words"; counting only words underestimates them badly
                       context_tokens=max(200, int(words * 1.4), len(text) // 3),
                       ).normalized()
