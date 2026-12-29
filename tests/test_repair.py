import io
import json
import sys

import pytest

from odinson_switchwright import config as config_module
from odinson_switchwright.cli import main
from odinson_switchwright.providers import Response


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
