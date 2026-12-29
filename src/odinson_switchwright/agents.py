"""Specialist agent registry."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Agent:
    name: str
    role: str                              # one-line description
    system: str                            # system prompt
    kinds: tuple = ("general",)            # task kinds it handles
    default_complexity: Optional[float] = None
    default_importance: Optional[float] = None
    can_request: tuple = ()                # agent names it may ask for help (bounded)
    # Optional per-agent routing constraints:
    pin_models: tuple = ()                 # only these model ids
    exclude_models: tuple = ()
    exclude_families: tuple = ()

    def handles(self, kind: str) -> bool:
        return kind in self.kinds or "general" in self.kinds


class UnknownAgent(KeyError):
    def __str__(self):
        return self.args[0]


class AgentRegistry:
    def __init__(self):
        self._a: dict = {}

    def register(self, agent: Agent) -> Agent:
        if agent.name in self._a:
            raise ValueError(f"agent {agent.name!r} already registered")
        self._a[agent.name] = agent
        return agent

    def get(self, name: str) -> Agent:
        try:
            return self._a[name]
        except KeyError:
            raise UnknownAgent(f"unknown agent {name!r}; known: {sorted(self._a)}")

    def names(self) -> list:
        return sorted(self._a)

    def for_kind(self, kind: str) -> Optional[Agent]:
        exact = [a for a in self._a.values() if kind in a.kinds]
        if exact:
            return sorted(exact, key=lambda a: a.name)[0]
        general = [a for a in self._a.values() if "general" in a.kinds]
        return sorted(general, key=lambda a: a.name)[0] if general else None

    @classmethod
    def from_config(cls, items: list) -> "AgentRegistry":
        r = cls()
        for it in items:
            it = dict(it)
            for k in ("kinds", "can_request", "pin_models", "exclude_models", "exclude_families"):
                if k in it:
                    it[k] = tuple(it[k])
            r.register(Agent(**it))
        return r
