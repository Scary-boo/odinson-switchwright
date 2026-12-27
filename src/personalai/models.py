"""Core data types: task profiles, model specs, routing decisions."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

TASK_KINDS = (
    "architecture", "coding", "debugging", "research", "review",
    "security", "summarize", "routine", "planning", "general",
)


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(x)))


@dataclass(frozen=True)
class TaskProfile:
    """What the router needs to know about a piece of work."""

    kind: str = "general"
    complexity: float = 0.5   # 0 trivial .. 1 very hard
    importance: float = 0.5   # 0 throwaway .. 1 critical
    context_tokens: int = 2000
    max_output_tokens: int = 1500

    def normalized(self) -> "TaskProfile":
        kind = self.kind if self.kind in TASK_KINDS else "general"
        return TaskProfile(kind, clamp(self.complexity), clamp(self.importance),
                           max(0, int(self.context_tokens)), max(1, int(self.max_output_tokens)))


@dataclass
class ModelSpec:
    id: str                      # unique handle, e.g. "claude-sonnet"
    provider: str                # key into the provider table
    model: str                   # name sent to the provider
    family: str = "unknown"      # vendor family; used to pick independent reviewers
    strengths: dict = field(default_factory=dict)  # kind -> 0..1 capability estimate
    context: int = 8192
    speed: float = 0.5           # 0 slow .. 1 fast
    resource: float = 0.3        # 0 light .. 1 heavy (allowance, compute, energy)
    billing: str = "subscription"  # subscription | free | metered
    local: bool = False
    enabled: bool = True

    def quality(self, kind: str) -> float:
        s = self.strengths
        return clamp(s.get(kind, s.get("general", 0.5)))


@dataclass
class Allowance:
    """Remaining provider allowance, as reported by the user or a usage probe."""

    provider: str
    remaining: float             # fraction 0..1 of the current window
    resets_at: Optional[float] = None   # epoch seconds
    window_hours: Optional[float] = None
    checked_at: float = 0.0
    note: str = ""


@dataclass
class Candidate:
    model: ModelSpec
    score: float
    parts: dict


@dataclass
class Decision:
    task: TaskProfile
    candidates: list              # ranked best-first, list[Candidate]
    rejected: list                # list[(model_id, reason)]
    notes: list = field(default_factory=list)

    @property
    def chosen(self) -> Optional[Candidate]:
        return self.candidates[0] if self.candidates else None

    def explain(self) -> dict:
        return {
            "task": self.task.__dict__,
            "ranked": [{"model": c.model.id, "score": round(c.score, 4), **{k: (round(v, 3) if isinstance(v, float) else v)
                        for k, v in c.parts.items()}} for c in self.candidates],
            "rejected": [{"model": m, "reason": r} for m, r in self.rejected],
            "notes": list(self.notes),
        }
