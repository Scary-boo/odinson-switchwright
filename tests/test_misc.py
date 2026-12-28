import json
import sys

import pytest

from odinson_switchwright.approvals import ApprovalDenied, ApprovalGate
from odinson_switchwright.classify import classify
from odinson_switchwright.config import build_system
from odinson_switchwright.events import EventLog
from odinson_switchwright.providers import CommandProvider, ProviderError, Request, build_provider


def test_classify_kinds_and_override():
    assert classify("Fix this traceback in the parser").kind == "debugging"
    assert classify("Do a security audit of the login flow").kind == "security"
    assert classify("rename these files").complexity < classify("design a distributed migration end-to-end").complexity
    assert classify("anything", kind="coding", complexity=0.9, importance=0.1).complexity == 0.9


def test_approval_defaults_deny_high_risk_without_approver():
    g = ApprovalGate()
    assert g.check("read") and g.check("local_write")
    assert not g.check("publish", "pull request")
    assert not g.check("something_unknown")
    with pytest.raises(ApprovalDenied):
        g.require("spend")


def test_approval_with_approver_and_logging():
    ev = EventLog(None)
    g = ApprovalGate(ask=lambda a, d: a == "publish", events=ev)
    assert g.check("publish") and not g.check("spend")
    assert [e["approved"] for e in ev.memory] == [True, False]


def test_event_log_roundtrip(tmp_path):
    p = tmp_path / "e.jsonl"
    log = EventLog(p, run_id="r1")
    log.emit("x", a=1)
    EventLog(p, run_id="r2").emit("y")
    assert [e["type"] for e in EventLog.read(p, "r1")] == ["x"]
    assert len(EventLog.read(p)) == 2


def test_command_provider_runs_without_shell(tmp_path):
    p = CommandProvider("c", [sys.executable, "-c", "import sys;print('hi '+sys.argv[1]+' session_id: abc')", "{prompt}"],
                        strip_regex=r"\s*session_id:.*")
    r = p.complete(Request("m", "there"))
    assert r.text == "hi there"
    bad = CommandProvider("c", [sys.executable, "-c", "import sys;sys.stderr.write('429 rate limit');sys.exit(1)"])
    with pytest.raises(ProviderError) as e:
        bad.complete(Request("m", "x"))
    assert e.value.kind == "rate_limit"


def test_missing_api_key_is_auth_error(monkeypatch):
    monkeypatch.delenv("NOPE_KEY", raising=False)
    p = build_provider("o", {"type": "openai_compat", "api_key_env": "NOPE_KEY"})
    with pytest.raises(ProviderError) as e:
        p.complete(Request("m", "x"))
    assert e.value.kind == "auth"


def test_build_system_from_config(tmp_path):
    cfg = {"providers": {"m": {"type": "mock"}},
           "models": [{"id": "m1", "provider": "m", "model": "m1", "family": "f", "strengths": {"general": 0.8}}],
           "agents": [{"name": "a", "role": "r", "system": "s", "kinds": ["general"]}],
           "allowances": {"m": {"remaining": 0.7}}}
    s = build_system(cfg, base_dir=tmp_path)
    r = s.executor.call(classify("hello"), "hello")
    assert r.ok and r.model_id == "m1"
    assert (tmp_path / ".odinson-switchwright" / "events.jsonl").exists()
