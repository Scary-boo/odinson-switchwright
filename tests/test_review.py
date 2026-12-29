import pytest
from odinson_switchwright.classify import classify
from odinson_switchwright.config import build_system
from odinson_switchwright.providers import Response
from odinson_switchwright.review import _evidence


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
