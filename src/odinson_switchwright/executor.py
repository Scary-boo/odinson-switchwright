"""Execute a task on the best model, with error recovery, fallback and escalation."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional

from .events import EventLog
from .models import Decision, TaskProfile
from .providers import Provider, ProviderError, Request
from .router import Router
from .usage import UsageStore

DEFAULT_COOLDOWN = {"rate_limit": 300.0, "auth": 3600.0, "unavailable": 600.0}


@dataclass
class CallResult:
    ok: bool
    text: str = ""
    model_id: str = ""
    served_model: str = ""
    attempts: list = field(default_factory=list)
    decision: Optional[Decision] = None
    error: str = ""
    latency: float = 0.0
    tokens_in: Optional[int] = None
    tokens_out: Optional[int] = None
    truncated: bool = False       # the provider stopped at the output limit


class Executor:
    def __init__(self, router: Router, providers: Dict[str, Provider], usage: UsageStore, events: EventLog,
                 sleep: Callable[[float], None] = time.sleep, transient_retries: int = 1, gate=None):
        self.gate = gate                      # optional ApprovalGate; metered models need 'spend' approval
        self.router, self.providers, self.usage, self.events = router, providers, usage, events
        self.sleep, self.transient_retries = sleep, transient_retries

    def call(self, task: TaskProfile, prompt: str, system: str = "", *,
             check: Optional[Callable[[str], bool]] = None, max_attempts: Optional[int] = None,
             exclude_families=(), exclude_models=(), label: str = "", timeout: float = 120.0,
             meta: Optional[dict] = None, cancel=None) -> CallResult:
        """Route, call, recover.

        - rate_limit  -> cool the provider down, move to the next candidate
        - transient   -> retry the same model once with backoff, then next candidate
        - auth/unavailable -> cool the provider down, next candidate
        - bad_request -> not retried on the same model; next candidate
        - check() fails -> record a quality failure and ESCALATE to a model rated
          stronger for this task kind (never re-run the same ineffective model)
        """
        task = task.normalized()
        max_attempts = max_attempts or self.router.policy.max_attempts
        tried, attempts, floor_q = set(exclude_models), [], None
        decision = self.router.decide(task, exclude_models=tried, exclude_families=exclude_families)
        self.events.emit("route", label=label, task=task.__dict__, decision=decision.explain())
        first_decision = decision
        for _ in range(max_attempts):
            if cancel is not None and cancel.cancelled:
                self.events.emit("cancelled", label=label, reason=cancel.reason)
                return CallResult(False, attempts=attempts, decision=first_decision, error="cancelled: " + cancel.reason)
            cand = decision.chosen
            if cand is None:
                reasons = {a["model"]: a["outcome"] for a in attempts}
                reasons.update((m, r) for m, r in decision.rejected[:6] if m not in reasons)
                err = "no eligible model: " + "; ".join(f"{m}: {r}" for m, r in reasons.items())
                self.events.emit("route_failed", label=label, error=err)
                return CallResult(False, attempts=attempts, decision=first_decision, error=err)
            m = cand.model
            tried.add(m.id)
            res = self._try_model(m, task, prompt, system, timeout, label, attempts, meta, cancel)
            if res is not None:
                if check is not None and not self._passes(check, res.text):
                    self.usage.record_call(self.events.run_id, m.id, m.provider, task.kind, False, res.latency,
                                           res.tokens_in, res.tokens_out, "check_failed")      # one record, ok=0
                    attempts.append({"model": m.id, "outcome": "check_failed"})
                    self.events.emit("check_failed", label=label, model=m.id)
                    floor_q = m.quality(task.kind)       # escalate strictly above this model
                    decision = self.router.decide(task, exclude_models=tried, exclude_families=exclude_families,
                                                  require_quality_above=floor_q)
                    self.events.emit("escalate", label=label, from_model=m.id,
                                     to=[c.model.id for c in decision.candidates[:3]])
                    continue
                self.usage.record_call(self.events.run_id, m.id, m.provider, task.kind, True, res.latency,
                                       res.tokens_in, res.tokens_out)
                self.events.emit("call_ok", label=label, model=m.id, served=res.served_model,
                                 latency=round(res.latency, 3), tin=res.tokens_in, tout=res.tokens_out,
                                 truncated=res.truncated)
                attempts.append({"model": m.id, "outcome": "ok"})
                res.attempts, res.decision = attempts, first_decision
                return res
            decision = self.router.decide(task, exclude_models=tried, exclude_families=exclude_families,
                                          require_quality_above=floor_q)
        err = "attempts exhausted: " + "; ".join(f"{a['model']}: {a['outcome']}" for a in attempts)
        return CallResult(False, attempts=attempts, decision=first_decision, error=err)

    @staticmethod
    def _passes(check, text) -> bool:
        try:
            return bool(check(text))
        except Exception:
            return False

    def _try_model(self, m, task, prompt, system, timeout, label, attempts, meta, cancel=None) -> Optional[CallResult]:
        prov = self.providers.get(m.provider)
        if prov is None:
            attempts.append({"model": m.id, "outcome": "no_provider"})
            self.usage.set_cooldown(m.id, 3600, "provider not configured")
            return None
        if m.billing == "metered" and self.gate is not None and not self.gate.check("spend", f"metered model {m.id}"):
            attempts.append({"model": m.id, "outcome": "spend_not_approved"})
            self.usage.set_cooldown(m.id, 600, "spend not approved")
            return None
        req = Request(m.model, prompt, system, task.max_output_tokens, timeout=timeout, meta=meta or {}, cancel=cancel)
        for retry in range(self.transient_retries + 1):
            t0 = time.time()
            self.events.emit("call_start", label=label, model=m.id, provider=m.provider, retry=retry)
            try:
                try:
                    r = prov.complete(req)
                except ProviderError:
                    raise
                except Exception as ex:                    # malformed reply, protocol error: fail over, don't crash
                    raise ProviderError("transient", f"{type(ex).__name__}: {ex}")
            except ProviderError as e:
                lat = time.time() - t0
                if e.kind == "cancelled":            # caller's choice, not the model's fault: no penalty, no cooldown
                    self.events.emit("call_cancelled", label=label, model=m.id)
                    attempts.append({"model": m.id, "outcome": "cancelled"})
                    return None
                self.usage.record_call(self.events.run_id, m.id, m.provider, task.kind, False, lat, 0, 0, e.kind)
                self.events.emit("call_error", label=label, model=m.id, kind=e.kind, message=e.message[:200])
                if e.kind == "transient" and retry < self.transient_retries:
                    attempts.append({"model": m.id, "outcome": e.kind})
                    self.sleep(min(2.0 * (retry + 1), 8.0))
                    continue
                if e.kind in DEFAULT_COOLDOWN:
                    secs = e.retry_after or DEFAULT_COOLDOWN[e.kind]
                    key = m.id if e.kind == "unavailable" and m.local else "provider:" + m.provider
                    self.usage.set_cooldown(key, secs, e.kind)
                    self.events.emit("cooldown", key=key, seconds=secs, reason=e.kind)
                attempts.append({"model": m.id, "outcome": e.kind})
                return None
            return CallResult(True, r.text, m.id, r.served_model or m.model, latency=r.latency or (time.time() - t0),
                              tokens_in=r.tokens_in, tokens_out=r.tokens_out,
                              truncated=bool(r.meta.get("truncated")))
        return None
