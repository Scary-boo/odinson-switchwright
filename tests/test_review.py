import pytest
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
