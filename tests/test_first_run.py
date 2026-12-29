import io
import json
import sys

import pytest

from odinson_switchwright.cli import main


class Terminal(io.StringIO):
    def isatty(self):
        return True


def test_review_works_straight_after_init(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "workspace-text").mkdir()
    (tmp_path / "workspace-text" / "a.txt").write_text("the pool size is five\n", encoding="utf-8")
    assert main(["init"]) == 0
    monkeypatch.setattr(sys, "stdin", Terminal("yes\n"))
    monkeypatch.setattr(sys, "stdout", Terminal())
    monkeypatch.setattr(sys, "stderr", Terminal())
    # the offline mock cannot quote the file, so 2 = "ran, evidence not verified"
    assert main(["review", "pool?", "--file", "a.txt"]) == 2
    assert "unknown agent" not in sys.stderr.getvalue()


@pytest.mark.parametrize("config, message", [
    ("{bad", "not valid JSON"),
    ("[]", "top level"),
    ('{"models": []}', "non-empty"),
    ('{"models": [{"id": "x"}]}', 'needs a "provider"'),
    ('{"providers": {}, "models": [{"id": "x", "provider": "p", "model": "m"}]}', "not defined"),
    ('{"providers": {"p": {"type": "nope"}}, "models": [{"id": "x", "provider": "p", "model": "m"}]}', "unknown type"),
])
def test_bad_config_is_one_line_not_a_traceback(tmp_path, capsys, config, message):
    path = tmp_path / "c.json"
    path.write_text(config, encoding="utf-8")
    for command in (["run", "hi"], ["check"], ["memory"]):
        code = main(["--config", str(path), "--base-dir", str(tmp_path), *command])
        err = capsys.readouterr().err
        if message == "unknown type" and command != ["run", "hi"]:
            continue  # only building a provider notices its type
        assert code == 1 and message in err and "Traceback" not in err


def test_unknown_agent_and_legacy_console_do_not_crash(tmp_path, monkeypatch):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"providers": {"d": {"type": "mock"}},
                                "models": [{"id": "d", "provider": "d", "model": "d"}]}), encoding="utf-8")
    base = ["--config", str(path), "--base-dir", str(tmp_path)]
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    assert main(base + ["memory", "add", "likes \u2192 arrows"]) == 0
    assert main(base + ["memory"]) == 0
    assert main(base + ["collab", "g", "--author", "a", "--reviewer", "b"]) == 1
    sys.stdout.flush()
    assert b"\\u2192" in raw.getvalue()
