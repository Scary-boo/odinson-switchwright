from odinson_switchwright.providers import Response, CommandProvider, Request
import sys


def test_unreported_tokens_are_unknown_not_zero(usage):
    usage.record_call("r", "m", "p", "general", True, 1.0)                    # provider reported nothing
    s = usage.summary()[0]
    assert s["tokens_in"] is None and s["tokens_out"] is None and s["calls_with_token_counts"] == 0


def test_mixed_known_and_unknown_counts_only_known(usage):
    usage.record_call("r", "m", "p", "general", True, 1.0, 100, 10)
    usage.record_call("r", "m", "p", "general", True, 1.0)
    s = usage.summary()[0]
    assert s["calls"] == 2 and s["calls_with_token_counts"] == 1 and s["tokens_in"] == 100


def test_command_provider_reports_unknown_tokens():
    r = CommandProvider("c", [sys.executable, "-c", "print('hi')"]).complete(Request("M", "x"))
    assert r.tokens_in is None and r.tokens_out is None
