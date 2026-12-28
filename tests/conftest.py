import pytest

from odinson_switchwright.agents import Agent, AgentRegistry
from odinson_switchwright.collab import Limits, Orchestrator
from odinson_switchwright.context import ProjectContext
from odinson_switchwright.events import EventLog
from odinson_switchwright.executor import Executor
from odinson_switchwright.models import ModelSpec
from odinson_switchwright.providers import MockProvider
from odinson_switchwright.resources import ResourceGuard
from odinson_switchwright.router import Policy, Router
from odinson_switchwright.usage import UsageStore

NOW = 1_000_000.0


def make_models():
    return [
        ModelSpec("big-a", "pa", "a-large", "famA", {"general": .9, "architecture": .95, "security": .95, "routine": .85}, 200000, .3, .8),
        ModelSpec("mid-b", "pb", "b-mid", "famB", {"general": .75, "architecture": .75, "security": .7, "routine": .8}, 128000, .6, .5),
        ModelSpec("small-c", "pc", "c-small", "famC", {"general": .45, "architecture": .3, "security": .3, "routine": .7}, 32000, .9, .2, billing="free"),
        ModelSpec("local-d", "pl", "d-local", "famD", {"general": .5, "architecture": .35, "security": .3, "routine": .72}, 8192, .5, .6, "free", True),
    ]


@pytest.fixture
def usage():
    u = UsageStore(":memory:")
    yield u
    u.close()


@pytest.fixture
def router(usage):
    return Router(make_models(), usage, ResourceGuard(), Policy(), clock=lambda: NOW)


@pytest.fixture
def events():
    return EventLog(None)


def build(usage, events, handlers=None, failures=None, limits=None, agents=None):
    handlers, failures = handlers or {}, failures or {}
    provs = {p: MockProvider(p, handlers.get(p), failures.get(p)) for p in ("pa", "pb", "pc", "pl")}
    router = Router(make_models(), usage, ResourceGuard(), Policy(), clock=lambda: NOW)
    ex = Executor(router, provs, usage, events, sleep=lambda s: None)
    reg = AgentRegistry()
    for a in agents or [
        Agent("architect", "designs", "You design.", ("architecture",), can_request=("security",)),
        Agent("security", "audits", "You audit.", ("security", "review"), can_request=("architect",)),
        Agent("coder", "codes", "You code.", ("coding", "general")),
    ]:
        reg.register(a)
    orch = Orchestrator(ex, reg, ProjectContext(":memory:"), events, limits or Limits())
    return orch, ex, provs, router
