from odinson_switchwright.models import TaskProfile
from odinson_switchwright.resources import ResourceGuard
from odinson_switchwright.router import Policy, Router
from conftest import NOW, make_models


def ids(d):
    return [c.model.id for c in d.candidates]


def test_hard_important_task_prefers_strongest(router):
    d = router.decide(TaskProfile("architecture", 0.9, 0.9))
    assert d.chosen.model.id == "big-a"
    assert any("underpowered" in r for _, r in d.rejected)       # weak models filtered out


def test_routine_task_prefers_cheap_fast_not_strongest(router):
    d = router.decide(TaskProfile("routine", 0.1, 0.1))
    assert d.chosen.model.id != "big-a"


def test_lower_usage_alone_does_not_win(usage, router):
    usage.set_allowance("pa", 0.2, now=NOW)      # strong model has less allowance left
    usage.set_allowance("pb", 1.0, now=NOW)
    d = router.decide(TaskProfile("security", 0.9, 0.95))
    assert d.chosen.model.id == "big-a"           # capability still decides a hard, critical task


def test_exhausted_allowance_is_rejected(usage, router):
    usage.set_allowance("pa", 0.0, now=NOW)
    d = router.decide(TaskProfile("architecture", 0.6, 0.5))
    assert "big-a" not in ids(d)
    assert ("big-a", "allowance exhausted") in d.rejected


def test_pace_aware_headroom(usage, router):
    # 50% left but 90% of the window still to go => on pace to run out => low headroom
    usage.set_allowance("pa", 0.5, resets_at=NOW + 0.9 * 5 * 3600, window_hours=5, now=NOW)
    usage.set_allowance("pb", 0.5, resets_at=NOW + 0.1 * 5 * 3600, window_hours=5, now=NOW)
    d = router.decide(TaskProfile("general", 0.5, 0.5))
    h = {c.model.id: c.parts["headroom"] for c in d.candidates}
    assert h["big-a"] < h["mid-b"]


def test_cooldown_excludes_provider(usage, router):
    usage.set_cooldown("provider:pa", 600, "rate_limit", now=NOW)
    d = router.decide(TaskProfile("architecture", 0.5, 0.5))
    assert "big-a" not in ids(d)


def test_context_too_large_rejected(router):
    d = router.decide(TaskProfile("general", 0.3, 0.3, context_tokens=60000))
    assert "local-d" not in ids(d) and "small-c" not in ids(d)


def test_resource_guard_excludes_local_when_busy(usage):
    r = Router(make_models(), usage, ResourceGuard(probe=lambda: "game running"), Policy(), clock=lambda: NOW)
    d = r.decide(TaskProfile("routine", 0.1, 0.1))
    assert "local-d" not in ids(d)
    assert any("resource guard" in why for m, why in d.rejected if m == "local-d")
    r2 = Router(make_models(), usage, ResourceGuard(probe=lambda: "game running"), Policy(local_when_busy="allow"), clock=lambda: NOW)
    assert "local-d" in ids(r2.decide(TaskProfile("routine", 0.1, 0.1)))


def test_metered_requires_opt_in(usage):
    ms = make_models()
    ms[0].billing = "metered"
    r = Router(ms, usage, ResourceGuard(), Policy(), clock=lambda: NOW)
    assert "big-a" not in ids(r.decide(TaskProfile("architecture", 0.9, 0.9)))
    r2 = Router(ms, usage, ResourceGuard(), Policy(allow_metered=True), clock=lambda: NOW)
    assert "big-a" in ids(r2.decide(TaskProfile("architecture", 0.9, 0.9)))


def test_history_lowers_unreliable_model(usage, router):
    for _ in range(8):
        usage.record_call("r", "mid-b", "pb", "general", False, 1.0, error_kind="transient", ts=NOW)
    d = router.decide(TaskProfile("general", 0.4, 0.4))
    rel = {c.model.id: c.parts["reliability"] for c in d.candidates}
    assert rel["mid-b"] < rel["big-a"]


def test_family_exclusion_for_independent_review(router):
    d = router.decide(TaskProfile("review", 0.5, 0.5), exclude_families=["famA"])
    assert all(c.model.family != "famA" for c in d.candidates)


def test_no_candidates_gives_empty_decision(usage):
    r = Router([], usage, ResourceGuard(), Policy(), clock=lambda: NOW)
    assert r.decide(TaskProfile()).chosen is None


def test_deterministic_ranking(router):
    a = ids(router.decide(TaskProfile("general", 0.5, 0.5)))
    b = ids(router.decide(TaskProfile("general", 0.5, 0.5)))
    assert a == b
