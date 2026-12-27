"""Collaborative execution: propose -> independent review -> revise -> coordinator reconcile.

Guard rails (all enforced in code, covered by tests):
  * independent review runs on a different model family than the author when one exists;
  * help requests ("ASK <agent>: <question>") are bounded by depth and a total budget,
    cannot target the asker or any agent already in the chain (no cycles), and identical
    questions are answered once (dedupe);
  * every step is a structured record in the event log and the shared project context;
  * file writes are serialised through ProjectContext claims.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional

from .agents import AgentRegistry
from .classify import classify
from .context import ProjectContext
from .events import EventLog
from .executor import CallResult, Executor
from .models import TaskProfile

ASK_RE = re.compile(r"^ASK\s+([A-Za-z0-9_\-]+)\s*:\s*(.+)$", re.M)
VERDICT_RE = re.compile(r"VERDICT\s*:\s*(APPROVE|REVISE)", re.I)


@dataclass
class Limits:
    max_help_depth: int = 2
    max_help_total: int = 4
    max_revisions: int = 1


@dataclass
class StepRecord:
    step: str
    agent: str
    model: str
    served: str
    family: str
    text: str
    ok: bool = True


@dataclass
class CollabResult:
    ok: bool
    final: str
    steps: list = field(default_factory=list)
    reconciled: bool = False
    review_verdict: str = ""
    error: str = ""

    def models_used(self) -> list:
        return sorted({s.model for s in self.steps})

    def families_used(self) -> list:
        return sorted({s.family for s in self.steps if s.family})


class Orchestrator:
    """The coordinator. Owns routing, delegation limits and final reconciliation."""

    def __init__(self, executor: Executor, registry: AgentRegistry, context: ProjectContext,
                 events: EventLog, limits: Optional[Limits] = None, cancel=None):
        self.cancel = cancel
        self.ex, self.reg, self.ctx, self.events = executor, registry, context, events
        self.limits = limits or Limits()
        self._help_count = 0
        self._answered: dict = {}

    # -- single agent step -------------------------------------------------
    def run_agent(self, agent_name: str, instruction: str, *, kind: Optional[str] = None,
                  complexity: Optional[float] = None, importance: Optional[float] = None,
                  exclude_families=(), check: Optional[Callable[[str], bool]] = None,
                  step: str = "work", chain=(), depth: int = 0) -> tuple:
        agent = self.reg.get(agent_name)
        k = kind or (agent.kinds[0] if agent.kinds else "general")
        prof = classify(instruction, kind=k,
                        complexity=complexity if complexity is not None else agent.default_complexity,
                        importance=importance if importance is not None else agent.default_importance)
        shared = self.ctx.summary_text()
        prompt = (f"Project notes so far:\n{shared}\n\n" if shared else "") + instruction
        if agent.can_request and depth < self.limits.max_help_depth:
            prompt += ("\n\nIf you truly need another specialist's input, reply with a single line "
                       "'ASK <agent>: <question>' (allowed: " + ", ".join(agent.can_request) + ") and nothing else.")
        res = self.ex.call(prof, prompt, agent.system, check=check, label=f"{agent_name}:{step}",
                           exclude_families=tuple(agent.exclude_families) + tuple(exclude_families),
                           exclude_models=tuple(agent.exclude_models), cancel=self.cancel)
        if not res.ok:
            return None, StepRecord(step, agent_name, "", "", "", res.error, ok=False)
        fam = self._family(res.model_id)
        text = res.text
        # help requests are only honoured while below the depth limit (prevents unbounded recursion)
        m = ASK_RE.match(text.strip()) if (agent.can_request and depth < self.limits.max_help_depth) else None
        if m:
            text = self._handle_help(agent_name, m.group(1), m.group(2).strip(), instruction, prof, chain, depth,
                                     exclude_families)
        rec = StepRecord(step, agent_name, res.model_id, res.served_model, fam, text)
        self.events.emit("step", step=step, agent=agent_name, model=res.model_id, served=res.served_model,
                         family=fam, chars=len(text), attempts=res.attempts)
        self.ctx.add_note(agent_name, step, text[:600])
        return res, rec

    def _family(self, model_id: str) -> str:
        return self.ex.router.models[model_id].family if model_id in self.ex.router.models else ""

    def _handle_help(self, asker, target, question, original, prof, chain, depth, exclude_families) -> str:
        chain = tuple(chain) + (asker,)
        refuse = None
        if target == asker or target in chain:
            refuse = "circular delegation refused"
        elif depth + 1 > self.limits.max_help_depth:
            refuse = "help depth limit reached"
        elif self._help_count >= self.limits.max_help_total:
            refuse = "help budget exhausted"
        elif target not in self.reg.names():
            refuse = f"unknown agent {target}"
        elif target not in self.reg.get(asker).can_request:
            refuse = f"{asker} may not ask {target}"
        if refuse:
            self.events.emit("help_refused", asker=asker, target=target, reason=refuse)
            return self._finish_without_help(asker, original, prof, refuse, exclude_families)
        key = hashlib.sha1(f"{target}|{question.lower()}".encode()).hexdigest()
        if key in self._answered:
            self.events.emit("help_deduped", asker=asker, target=target)
            answer = self._answered[key]
        else:
            self._help_count += 1
            self.events.emit("help_request", asker=asker, target=target, question=question[:200], depth=depth + 1)
            r, rec = self.run_agent(target, question, step="help", chain=chain, depth=depth + 1,
                                    exclude_families=exclude_families)
            answer = rec.text if r else f"(no answer: {rec.text})"
            self._answered[key] = answer
        r2, rec2 = self.run_agent(asker, f"{original}\n\nSpecialist input from {target}:\n{answer}\n\nNow produce the final answer.",
                                  step="after-help", chain=chain, depth=self.limits.max_help_depth,
                                  exclude_families=exclude_families)
        return rec2.text if r2 else answer

    def _finish_without_help(self, asker, original, prof, why, exclude_families) -> str:
        r, rec = self.run_agent(asker, f"{original}\n\n(Help is unavailable: {why}. Answer on your own.)",
                                step="solo", depth=self.limits.max_help_depth, exclude_families=exclude_families)
        return rec.text

    # -- the collaborative pipeline ---------------------------------------
    def collaborate(self, goal: str, author: str, reviewer: str, coordinator: Optional[str] = None,
                    kind: str = "general", importance: float = 0.7) -> CollabResult:
        tid = uuid.uuid4().hex[:8]
        if self.cancel is not None and self.cancel.cancelled:
            return CollabResult(False, "", [], error="cancelled: " + self.cancel.reason)
        self.ctx.upsert_task(tid, goal[:120], owner=author, status="running")
        steps = []
        # 1 proposal
        r1, s1 = self.run_agent(author, goal, kind=kind, importance=importance, step="proposal")
        steps.append(s1)
        if not r1 or (self.cancel is not None and self.cancel.cancelled):
            self.ctx.upsert_task(tid, goal[:120], author, "failed")
            return CollabResult(False, "", steps, error="proposal failed: " + s1.text)
        # 2 independent review on a different family when possible
        review_prompt = (f"Goal:\n{goal}\n\nProposal to review:\n{s1.text}\n\nList concrete defects, risks or missing pieces. "
                         "End with a line 'VERDICT: APPROVE' or 'VERDICT: REVISE'.")
        r2, s2 = self.run_agent(reviewer, review_prompt, kind="review", importance=importance, step="review",
                                exclude_families=(s1.family,) if s1.family else ())
        if not r2:   # no independent family available: fall back to any model, but record it
            self.events.emit("review_not_independent", reason="no other family available")
            r2, s2 = self.run_agent(reviewer, review_prompt, kind="review", importance=importance, step="review")
        steps.append(s2)
        vm = VERDICT_RE.search(s2.text) if r2 else None
        verdict = vm.group(1).upper() if vm else ("UNSPECIFIED" if r2 else "NONE")
        current = s1.text
        # 3 revise while the reviewer objects (bounded)
        for i in range(self.limits.max_revisions if verdict == "REVISE" else 0):
            r3, s3 = self.run_agent(author, f"{goal}\n\nYour proposal:\n{current}\n\nReviewer feedback:\n{s2.text}\n\n"
                                    "Produce an improved version that addresses every valid point; say which points you reject and why.",
                                    kind=kind, importance=importance, step=f"revision{i+1}")
            steps.append(s3)
            if r3:
                current = s3.text
        # 4 coordinator reconciles
        coord = coordinator or author
        r4, s4 = self.run_agent(coord, f"Goal:\n{goal}\n\nCandidate:\n{current}\n\nIndependent review:\n{s2.text}\n\n"
                                "As coordinator, decide: produce the final integrated result, resolving any disagreement. "
                                "Begin with one line 'DECISION: <what you accepted/rejected and why>'.",
                                kind=kind, importance=importance, step="reconcile")
        steps.append(s4)
        final = s4.text if r4 else current
        self.ctx.upsert_task(tid, goal[:120], coord, "done", result={"verdict": verdict, "models": [s.model for s in steps]})
        self.events.emit("collab_done", task=tid, verdict=verdict, models=[s.model for s in steps],
                         families=sorted({s.family for s in steps if s.family}))
        return CollabResult(True, final, steps, reconciled=bool(r4), review_verdict=verdict)

    # -- parallel independent subtasks ------------------------------------
    def fan_out(self, subtasks: list, max_workers: int = 3) -> list:
        """subtasks: list of dicts {agent, instruction, kind?}. Runs independent work in threads."""
        from concurrent.futures import ThreadPoolExecutor
        seen, uniq = set(), []
        for s in subtasks:                                   # dedupe identical work
            k = hashlib.sha1(json.dumps([s["agent"], s["instruction"]]).encode()).hexdigest()
            if k not in seen:
                seen.add(k); uniq.append(s)
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [pool.submit(self.run_agent, s["agent"], s["instruction"], kind=s.get("kind"),
                                step=s.get("step", "subtask")) for s in uniq]
            return [f.result()[1] for f in futs]
