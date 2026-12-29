"""Load a JSON config and wire up the whole system."""
from __future__ import annotations

import json
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Optional

from .agents import AgentRegistry
from .approvals import ApprovalGate
from .collab import Limits, Orchestrator
from .context import ProjectContext
from .events import EventLog
from .executor import Executor
from .models import ModelSpec
from .providers import Provider, build_provider
from .resources import ResourceGuard
from .router import Policy, Router
from .usage import UsageStore


@dataclass
class System:
    router: Router
    executor: Executor
    orchestrator: Orchestrator
    usage: UsageStore
    events: EventLog
    context: ProjectContext
    registry: AgentRegistry
    approvals: ApprovalGate
    providers: dict


# Used when a config names no agents, so `review` works straight after `init`.
DEFAULT_AGENTS = (
    {"name": "analyst", "role": "proposes an explanation", "system": "Analyse the given sources carefully."},
    {"name": "skeptic", "role": "reviews the proposal", "system": "Challenge unsupported claims.", "kinds": ["review"]},
    {"name": "lead", "role": "reconciles", "system": "Give the final answer, keeping only supported claims."},
)


def load_config(path) -> dict:
    """Read a JSON config; raises ValueError with a message a user can act on."""
    try:
        cfg = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"{path}: not valid JSON ({exc})") from None

    def need(ok, what):
        if not ok:
            raise ValueError(f"{path}: {what}")

    need(isinstance(cfg, dict), "the top level must be an object")
    providers, models = cfg.get("providers", {}), cfg.get("models", [])
    need(isinstance(providers, dict) and all(isinstance(p, dict) for p in providers.values()),
         '"providers" must be an object of objects')
    need(isinstance(models, list) and models, '"models" must be a non-empty list')
    known = {f.name for f in fields(ModelSpec)}
    for n, model in enumerate(models, 1):
        need(isinstance(model, dict), f"model {n} must be an object")
        for key in ("id", "provider", "model"):
            need(isinstance(model.get(key), str) and model[key], f'model {n} needs a "{key}" text value')
        need(set(model) <= known, f"model {n} has unknown setting(s): {', '.join(sorted(set(model) - known))}")
        need(model["provider"] in providers, f'model {n} uses provider "{model["provider"]}", which is not defined')
    return cfg


def build_system(cfg: dict, base_dir=".", providers: Optional[dict] = None, ask=None, clock=None,
                 *, ephemeral_context=False) -> System:
    base = Path(base_dir)
    data = base / cfg.get("data_dir", ".odinson-switchwright")
    events = EventLog(data / "events.jsonl")
    usage = UsageStore(data / "usage.db")
    context = ProjectContext(":memory:" if ephemeral_context else data / "context.db", cfg.get("project", "default"))
    provs = providers if providers is not None else {n: build_provider(n, c) for n, c in cfg.get("providers", {}).items()}
    models = [ModelSpec(**m) for m in cfg.get("models", [])]
    g = cfg.get("resource_guard", {})
    guard = ResourceGuard(g.get("flag_file"), g.get("busy_processes", ()))
    pol = cfg.get("policy", {})
    policy = Policy(pol.get("allow_metered", False), pol.get("local_when_busy", "avoid"), pol.get("max_attempts", 3))
    kw = {"clock": clock} if clock else {}
    router = Router(models, usage, guard, policy, **kw)
    for prov, a in cfg.get("allowances", {}).items():
        usage.set_allowance(prov, a["remaining"], a.get("resets_at"), a.get("window_hours"), a.get("note", ""))
    reg = AgentRegistry.from_config(cfg.get("agents") or DEFAULT_AGENTS)
    lim = Limits(**cfg.get("limits", {}))
    gate = ApprovalGate(ask, cfg.get("approvals", {}).get("auto_max", "local_write"), events)
    ex = Executor(router, provs, usage, events, gate=gate)
    orch = Orchestrator(ex, reg, context, events, lim)
    return System(router, ex, orch, usage, events, context, reg, gate, provs)
