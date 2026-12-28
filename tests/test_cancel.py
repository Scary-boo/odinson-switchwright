import sys
import time

from odinson_switchwright.cancel import CancelToken
from odinson_switchwright.models import TaskProfile
from odinson_switchwright.providers import CommandProvider, ProviderError, Request
from conftest import build


def test_cancel_before_call_makes_no_provider_call(usage, events):
    _, ex, provs, _ = build(usage, events)
    tok = CancelToken(); tok.cancel("user")
    r = ex.call(TaskProfile("general"), "q", cancel=tok)
    assert not r.ok and "cancelled" in r.error
    assert all(not p.calls for p in provs.values())


def test_cancelled_call_is_not_counted_against_model(usage, events):
    tok = CancelToken()

    def handler(req):
        raise ProviderError("cancelled", "stop")
    _, ex, provs, _ = build(usage, events, handlers={p: handler for p in ("pa", "pb", "pc", "pl")})
    ex.call(TaskProfile("general"), "q", cancel=tok)
    assert all(usage.stats(m)["n"] == 0 for m in ("big-a", "mid-b", "small-c", "local-d"))
    assert usage.cooldown("provider:pa", now=1_000_000.0) is None


def test_command_provider_kills_child_on_cancel():
    tok = CancelToken()
    p = CommandProvider("c", [sys.executable, "-c", "import time; time.sleep(30)"])
    import threading
    threading.Timer(0.6, tok.cancel).start()
    t0 = time.time()
    try:
        p.complete(Request("m", "x", timeout=20, cancel=tok))
        assert False, "should have been cancelled"
    except ProviderError as e:
        assert e.kind == "cancelled"
    assert time.time() - t0 < 5


def test_orchestrator_stops_when_cancelled(usage, events):
    orch, *_ = build(usage, events)
    orch.cancel = CancelToken(); orch.cancel.cancel("stop")
    res = orch.collaborate("g", "architect", "security", kind="architecture")
    assert not res.ok and "cancelled" in res.error
