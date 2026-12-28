from odinson_switchwright.collab import Limits
from conftest import build


def echo(tag):
    return lambda req: f"{tag}: {req.prompt[-40:]}"


def test_review_uses_different_family_than_author(usage, events):
    h = {"pa": echo("A"), "pb": lambda r: "Looks fine.\nVERDICT: APPROVE", "pc": echo("C"), "pl": echo("L")}
    orch, *_ = build(usage, events, handlers=h)
    res = orch.collaborate("design the thing", "architect", "security", kind="architecture")
    assert res.ok
    steps = {s.step: s for s in res.steps}
    assert steps["proposal"].family != steps["review"].family
    assert res.review_verdict == "APPROVE" and res.reconciled
    assert [s.step for s in res.steps] == ["proposal", "review", "reconcile"]


def test_revise_verdict_triggers_one_revision(usage, events):
    h = {"pa": echo("A"), "pb": lambda r: "Missing tests.\nVERDICT: REVISE", "pc": echo("C"), "pl": echo("L")}
    orch, *_ = build(usage, events, handlers=h)
    res = orch.collaborate("design the thing", "architect", "security", kind="architecture")
    assert [s.step for s in res.steps] == ["proposal", "review", "revision1", "reconcile"]


def test_help_request_answered_once_and_recorded(usage, events):
    calls = {"n": 0}

    def arch(req):
        calls["n"] += 1
        if "specialist input from" in req.prompt:
            return "final design using security advice"
        return "ASK security: is token storage safe?"
    h = {"pa": arch, "pb": lambda r: "use a keyring", "pc": arch, "pl": arch}
    orch, *_ = build(usage, events, handlers=h)
    _, rec = orch.run_agent("architect", "design auth", kind="architecture", importance=0.9)
    assert "final design" in rec.text
    types = [e["type"] for e in events.memory]
    assert types.count("help_request") == 1


def test_circular_help_is_refused(usage, events):
    # architect asks security; security asks architect back => must be refused, not looped
    def asker(req):
        if "specialist input from" in req.prompt or "Help is unavailable" in req.prompt:
            return "done"
        return "ASK architect: what do you think?" if "audit" in req.prompt else "ASK security: audit this"
    h = {p: asker for p in ("pa", "pb", "pc", "pl")}
    orch, *_ = build(usage, events, handlers=h)
    _, rec = orch.run_agent("architect", "design x", kind="architecture", importance=0.9)
    refused = [e for e in events.memory if e["type"] == "help_refused"]
    assert rec.text and (refused or sum(e["type"] == "help_request" for e in events.memory) <= 2)


def test_help_budget_enforced(usage, events):
    h = {p: (lambda r: "done" if ("Specialist" in r.prompt or "unavailable" in r.prompt) else "ASK security: q%d" % len(r.prompt))
         for p in ("pa", "pb", "pc", "pl")}
    orch, *_ = build(usage, events, handlers=h, limits=Limits(max_help_total=1))
    orch.run_agent("architect", "a", kind="architecture", importance=0.9)
    orch.run_agent("architect", "b", kind="architecture", importance=0.9)
    assert sum(e["type"] == "help_request" for e in events.memory) == 1
    assert any(e["type"] == "help_refused" for e in events.memory)


def test_fan_out_dedupes_identical_work(usage, events):
    orch, _, provs, _ = build(usage, events)
    out = orch.fan_out([{"agent": "coder", "instruction": "x"}, {"agent": "coder", "instruction": "x"},
                        {"agent": "coder", "instruction": "y"}])
    assert len(out) == 3 and out[0] is out[1]                       # aligned with input, duplicates share one run
    assert sum(len(p.calls) for p in provs.values()) == 2           # identical work executed once


def test_file_claims_prevent_conflicting_writes(usage, events):
    orch, *_ = build(usage, events)
    assert orch.ctx.claim("a.py", "coder1")
    assert not orch.ctx.claim("a.py", "coder2")
    orch.ctx.release("a.py", "coder1")
    assert orch.ctx.claim("a.py", "coder2")


def test_failed_proposal_returns_error(usage, events):
    from odinson_switchwright.providers import ProviderError
    f = {p: [ProviderError("unavailable", "x")] * 5 for p in ("pa", "pb", "pc", "pl")}
    orch, *_ = build(usage, events, failures=f)
    res = orch.collaborate("g", "architect", "security", kind="architecture")
    assert not res.ok and "proposal failed" in res.error
