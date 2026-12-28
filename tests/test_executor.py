from odinson_switchwright.models import TaskProfile
from odinson_switchwright.providers import ProviderError
from conftest import build

T = TaskProfile("architecture", 0.9, 0.9)


def test_success_records_usage_and_events(usage, events):
    _, ex, provs, _ = build(usage, events)
    r = ex.call(T, "design it")
    assert r.ok and r.model_id == "big-a" and r.attempts[-1]["outcome"] == "ok"
    assert usage.stats("big-a")["ok"] == 1
    types = [e["type"] for e in events.memory]
    assert types[0] == "route" and "call_ok" in types


def test_rate_limit_falls_back_and_cools_down(usage, events):
    _, ex, provs, router = build(usage, events, failures={"pa": [ProviderError("rate_limit", "x", 120)]})
    r = ex.call(TaskProfile("architecture", 0.5, 0.5), "q")
    assert r.ok and r.model_id != "big-a"
    assert usage.cooldown("provider:pa", now=1_000_000.0) is not None
    assert any(a["outcome"] == "rate_limit" for a in r.attempts)


def test_transient_retries_same_model_once(usage, events):
    _, ex, provs, _ = build(usage, events, failures={"pa": [ProviderError("transient", "blip")]})
    r = ex.call(T, "q")
    assert r.ok and r.model_id == "big-a" and len(provs["pa"].calls) == 2
    assert [a["outcome"] for a in r.attempts] == ["transient", "ok"]


def test_quality_check_failure_escalates_to_stronger_model(usage, events):
    weak = lambda req: "weak answer"
    handlers = {"pb": weak, "pc": weak, "pl": weak, "pa": lambda req: "GOOD answer"}
    _, ex, provs, _ = build(usage, events, handlers=handlers)
    first = ex.router.decide(TaskProfile("routine", 0.1, 0.1)).chosen.model.id
    assert first != "big-a"                                  # cheap model goes first for routine work
    r = ex.call(TaskProfile("routine", 0.1, 0.1), "q", check=lambda t: "GOOD" in t, max_attempts=4)
    models = [a["model"] for a in r.attempts]
    assert r.ok and r.model_id == "big-a"
    assert models[0] == first and models.count(first) == 1   # failed model is never retried
    assert any(a["outcome"] == "check_failed" for a in r.attempts)
    assert any(e["type"] == "escalate" for e in events.memory)


def test_all_providers_down_reports_clear_error(usage, events):
    f = {p: [ProviderError("unavailable", "down")] * 3 for p in ("pa", "pb", "pc", "pl")}
    _, ex, _, _ = build(usage, events, failures=f)
    r = ex.call(T, "q", max_attempts=6)
    assert not r.ok
    assert "excluded by caller" not in r.error
    assert all(f"{a['model']}: unavailable" in r.error for a in r.attempts)
    assert len(r.attempts) == 4


def test_no_provider_configured_skips_model(usage, events):
    _, ex, provs, _ = build(usage, events)
    del ex.providers["pa"]
    r = ex.call(T, "q")
    assert r.ok and r.model_id != "big-a"


def test_auth_error_cools_provider_and_moves_on(usage, events):
    _, ex, _, _ = build(usage, events, failures={"pa": [ProviderError("auth", "bad key")]})
    r = ex.call(T, "q")
    assert r.ok and r.model_id != "big-a"
    assert usage.cooldown("provider:pa", now=1_000_000.0)[1] == "auth"
