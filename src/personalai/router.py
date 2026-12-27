"""Provider-independent dynamic model router.

The router never hard-codes a preferred vendor. For each task it:
  1. rejects models that cannot do the job (disabled, cooling down, too little
     context, metered billing without opt-in, allowance exhausted, resource guard);
  2. drops models too weak for the task's difficulty (if any strong enough remain);
  3. scores what is left on capability, speed, allowance headroom (pace-aware),
     observed reliability and resource cost, with weights that shift with the
     task's complexity and importance.
Lower usage is never treated as better by itself: headroom is a mild term and only
becomes decisive when an allowance is nearly exhausted or on pace to run out.
"""
from __future__ import annotations

import time
from typing import Iterable, Optional

from .models import Candidate, Decision, ModelSpec, TaskProfile, clamp
from .resources import ResourceGuard
from .usage import STALE_AFTER_S, UsageStore

EXHAUSTED = 0.03
NEUTRAL_HEADROOM = 0.6


class Policy:
    def __init__(self, allow_metered=False, local_when_busy="avoid", max_attempts=3):
        self.allow_metered = allow_metered
        self.local_when_busy = local_when_busy   # "avoid" (exclude) | "allow"
        self.max_attempts = max_attempts


class Router:
    def __init__(self, models: Iterable[ModelSpec], usage: UsageStore,
                 guard: Optional[ResourceGuard] = None, policy: Optional[Policy] = None, clock=time.time):
        self.models = {m.id: m for m in models}
        self.usage = usage
        self.guard = guard or ResourceGuard()
        self.policy = policy or Policy()
        self.clock = clock

    # -- helpers -----------------------------------------------------------
    def _headroom(self, m: ModelSpec, now: float):
        """Return (headroom 0..1, state label)."""
        if m.local or m.billing == "free":
            return 1.0, "local/free"
        a = self.usage.get_allowance(m.provider)
        if a is None:
            return NEUTRAL_HEADROOM, "unknown"
        h = clamp(a.remaining)
        if a.resets_at and a.window_hours and a.resets_at > now:
            left_frac = clamp((a.resets_at - now) / (a.window_hours * 3600.0), 0.02, 1.0)
            pace = a.remaining / left_frac      # >=1 means we will not run out before reset
            h = clamp(min(1.0, pace))
        stale = (now - a.checked_at) > STALE_AFTER_S
        if stale:
            h = 0.5 * h + 0.5 * NEUTRAL_HEADROOM
        return h, ("stale" if stale else "fresh")

    def _reliability(self, m: ModelSpec, kind: str):
        st = self.usage.stats(m.id, kind)
        n, ok = st["n"], st["ok"]
        prior, k = 0.9, 3.0                      # optimistic prior, weak
        return (ok + prior * k) / (n + k), n

    def floor(self, t: TaskProfile) -> float:
        return 0.30 + 0.55 * t.complexity * (0.4 + 0.6 * t.importance)

    # -- main entry --------------------------------------------------------
    def decide(self, task: TaskProfile, exclude_models: Iterable[str] = (),
               exclude_families: Iterable[str] = (), require_quality_above: Optional[float] = None) -> Decision:
        t = task.normalized()
        now = self.clock()
        exclude_models, exclude_families = set(exclude_models), set(exclude_families)
        rejected, pool, notes = [], [], []
        busy = self.guard.busy()
        for m in self.models.values():
            if not m.enabled:
                rejected.append((m.id, "disabled")); continue
            if m.id in exclude_models:
                rejected.append((m.id, "excluded by caller")); continue
            if m.family in exclude_families:
                rejected.append((m.id, f"family {m.family} excluded (independent review)")); continue
            if m.billing == "metered" and not self.policy.allow_metered:
                rejected.append((m.id, "metered billing not approved")); continue
            cd = self.usage.cooldown(m.id, now) or self.usage.cooldown("provider:" + m.provider, now)
            if cd:
                rejected.append((m.id, f"cooling down ({cd[1] or 'error'})")); continue
            if t.context_tokens + t.max_output_tokens > m.context:
                rejected.append((m.id, f"context {m.context} too small")); continue
            if m.local and busy and self.policy.local_when_busy == "avoid":
                rejected.append((m.id, f"resource guard: {busy}")); continue
            if require_quality_above is not None and m.quality(t.kind) <= require_quality_above:
                rejected.append((m.id, "not stronger than failed model")); continue
            h, state = self._headroom(m, now)
            if state in ("fresh", "stale", "unknown") and not (m.local or m.billing == "free"):
                a = self.usage.get_allowance(m.provider)
                if a is not None and a.remaining <= EXHAUSTED and t.importance < 0.9:
                    rejected.append((m.id, "allowance exhausted")); continue
            pool.append((m, h, state))

        floor = self.floor(t)
        strong = [p for p in pool if p[0].quality(t.kind) >= floor]
        if strong and len(strong) < len(pool):
            for m, _, _ in pool:
                if m.quality(t.kind) < floor:
                    rejected.append((m.id, f"underpowered for task (quality {m.quality(t.kind):.2f} < {floor:.2f})"))
            pool = strong
        elif not strong and pool:
            notes.append(f"no model meets quality floor {floor:.2f}; ranking best available")

        wq = 0.45 + 0.30 * t.complexity * t.importance
        ws = 0.15 * (1.0 - 0.6 * t.importance) * (1.0 - 0.5 * t.complexity)
        wa, wr = 0.12, 0.18
        wc = 0.10 * (1.0 - t.importance)
        ranked = []
        for m, h, state in pool:
            q = m.quality(t.kind)
            rel, n = self._reliability(m, t.kind)
            score = wq * q + ws * m.speed + wa * h + wr * rel - wc * m.resource
            ranked.append(Candidate(m, score, {"quality": q, "speed": m.speed, "headroom": h, "allowance": state,
                                               "reliability": rel, "history_n": n, "resource": m.resource}))
        ranked.sort(key=lambda c: (-c.score, c.model.id))
        return Decision(t, ranked, rejected, notes)
