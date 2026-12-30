import pytest
from odinson_switchwright.classify import classify
from odinson_switchwright.config import build_system
from odinson_switchwright.providers import Response
from odinson_switchwright.review import _evidence
import io
import json
import sys
from odinson_switchwright import config as config_module
from odinson_switchwright.cli import main


def test_evidence_matches_only_exact_quotes_from_the_named_source():
    sources = {"a.txt": 'Top line\r\n  An "exact" quote\r\na b c d e f g\r\n'}
    final = (
        '  EVIDENCE a.txt: "  An "exact" quote  "  \r\n'
        'EVIDENCE b.txt: "An "exact" quote"\r\n'
        'EVIDENCE A.txt: "An "exact" quote"\r\n'
        'EVIDENCE a.txt: "An "exact"  quote"\r\n'
        'EVIDENCE a.txt: "a b c d e f g"\r\n'
        'EVIDENCE a.txt: missing quotes\r\n'
        'Not an EVIDENCE line.\r\n'
    )
    assert _evidence(final, sources) == [
        ("a.txt", 'An "exact" quote', "VERIFIED"),
        ("b.txt", 'An "exact" quote', "NOT FOUND"),
        ("A.txt", 'An "exact" quote', "NOT FOUND"),
        ("a.txt", 'An "exact"  quote', "NOT FOUND"),
        ("a.txt", "a b c d e f g", "NOT FOUND"),
        ("", "EVIDENCE a.txt: missing quotes", "NOT FOUND"),
    ]


@pytest.mark.parametrize("line", ['- EVIDENCE a.txt: "made up quote"', '2. **EVIDENCE** a.txt: "made up quote"',
                                  'As noted, EVIDENCE a.txt: "made up quote"', '`EVIDENCE a.txt: "made up quote"`'])
def test_decorated_evidence_lines_are_not_skipped(line):
    rows = _evidence(line, {"a.txt": "the real content"})
    assert [r[2] for r in rows] == ["NOT FOUND"]


def test_inline_citations_are_checked_one_by_one():
    rows = _evidence('See (EVIDENCE a.txt: "the real content") but (EVIDENCE a.txt: "made up words").',
                     {"a.txt": "the real content"})
    assert [(r[1], r[2]) for r in rows] == [("the real content", "VERIFIED"), ("made up words", "NOT FOUND")]


@pytest.mark.parametrize("verdict, families, quote, calls", [
    ("APPROVE", ("a", "b"), "the real content", 2),   # approved and verified: no third call
    ("APPROVE", ("a", "a"), "the real content", 3),   # same family is not independent
    ("APPROVE", ("a", "b"), "made up words", 3),      # a bad quote still gets reconciled
    ("REVISE", ("a", "b"), "the real content", 4),
])
def test_reconcile_is_skipped_only_when_safe(tmp_path, verdict, families, quote, calls):
    prompts = []

    class Fake:
        def complete(self, req):
            prompts.append(req.prompt)
            if "List concrete defects" in req.prompt:
                return Response("fine\nVERDICT: " + verdict)
            return Response(f'EVIDENCE a.txt: "{quote}"')

    cfg = {"providers": {"p": {}},
           "models": [{"id": f"m{i}", "provider": "p", "model": "x", "family": f} for i, f in enumerate(families)],
           "agents": [{"name": "w", "role": "w", "system": "w", "pin_models": []},
                      {"name": "r", "role": "r", "system": "r", "kinds": ["review"]}]}
    cfg["agents"][0]["exclude_models"] = ["m1"]
    system = build_system(cfg, base_dir=tmp_path, providers={"p": Fake()}, ephemeral_context=True)
    if families == ("a", "a"):
        system.router.models["m0"].strengths = {"general": 0.9}
    result = system.orchestrator.collaborate(
        "goal", "w", "r", "w", share_notes=False,
        accept=lambda text: all(row[2] == "VERIFIED" for row in _evidence(text, {"a.txt": "the real content"})))
    assert len(prompts) == calls and result.reconcile_skipped == (calls == 2)
    assert not any("project notes" in p for p in prompts)


def test_context_estimate_counts_characters_for_log_like_text():
    assert classify("2026-12-28T01:30:00Z checkout-api path=/cart/items/update-quantity-and-totals " * 400).context_tokens > 7000


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.mark.parametrize("retry, code, shown", [
    ('EVIDENCE a.txt: "the pool size is five"', 0, "the pool size is five"),
    ('EVIDENCE a.txt: "still made up words"', 2, "invented words here"),   # a failed retry is discarded
    ("no evidence at all", 2, "invented words here"),
])
def test_one_retry_when_quotes_fail(tmp_path, monkeypatch, retry, code, shown):
    prompts = []

    class Fake:
        def complete(self, req):
            prompts.append(req.prompt)
            if "failed the automatic quote check" in req.prompt:
                return Response(retry)
            if "List concrete defects" in req.prompt:
                return Response("fine\nVERDICT: APPROVE")
            return Response('EVIDENCE a.txt: "invented words here"')

    real = config_module.build_system
    def build(cfg, **kwargs):
        system = real(cfg, **kwargs)
        system.providers["p"] = Fake()
        return system

    monkeypatch.chdir(tmp_path)
    (tmp_path / "workspace-text").mkdir()
    (tmp_path / "workspace-text" / "a.txt").write_text("the pool size is five\n", encoding="utf-8")
    (tmp_path / "c.json").write_text(json.dumps({"providers": {"p": {"type": "mock"}},
                                     "models": [{"id": "m", "provider": "p", "model": "m"}]}), encoding="utf-8")
    monkeypatch.setattr("odinson_switchwright.review.build_system", build)
    out, err = Terminal(), Terminal()
    monkeypatch.setattr(sys, "stdin", Terminal("yes\n"))
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)

    rc = main(["--config", "c.json", "review", "pool?", "--file", "a.txt", "--out", "r.md"])
    assert rc == code, err.getvalue()
    assert sum("failed the automatic quote check" in p for p in prompts) == 1
    assert shown in out.getvalue()
    # the rejected quote stays on the record whether or not the retry worked
    assert "invented words here" in (tmp_path / "r.md").read_text(encoding="utf-8")


def test_cut_off_review_answer_warns(tmp_path, monkeypatch):
    class Fake:
        def complete(self, req):
            if "List concrete defects" in req.prompt:
                return Response("fine\nVERDICT: APPROVE")
            return Response('EVIDENCE a.txt: "the pool size is five"', meta={"truncated": True})

    real = config_module.build_system
    def build(cfg, **kwargs):
        system = real(cfg, **kwargs)
        system.providers["p"] = Fake()
        return system

    monkeypatch.chdir(tmp_path)
    (tmp_path / "workspace-text").mkdir()
    (tmp_path / "workspace-text" / "a.txt").write_text("the pool size is five\n", encoding="utf-8")
    (tmp_path / "c.json").write_text(json.dumps({"providers": {"p": {"type": "mock"}},
                                     "models": [{"id": "m", "provider": "p", "model": "m"}]}), encoding="utf-8")
    monkeypatch.setattr("odinson_switchwright.review.build_system", build)
    err = Terminal()
    monkeypatch.setattr(sys, "stdin", Terminal("yes\n"))
    monkeypatch.setattr(sys, "stdout", Terminal())
    monkeypatch.setattr(sys, "stderr", err)

    assert main(["--config", "c.json", "review", "pool?", "--file", "a.txt"]) == 0, err.getvalue()
    assert "the proposal answer was cut off" in err.getvalue()
