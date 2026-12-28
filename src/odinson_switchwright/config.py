"""Load a JSON config and wire up the whole system."""
from __future__ import annotations

import json
from dataclasses import dataclass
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


def load_config(path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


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
    reg = AgentRegistry.from_config(cfg.get("agents", []))
    lim = Limits(**cfg.get("limits", {}))
    gate = ApprovalGate(ask, cfg.get("approvals", {}).get("auto_max", "local_write"), events)
    ex = Executor(router, provs, usage, events, gate=gate)
    orch = Orchestrator(ex, reg, context, events, lim)
    return System(router, ex, orch, usage, events, context, reg, gate, provs)
