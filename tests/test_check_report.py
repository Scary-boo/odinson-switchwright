import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from odinson_switchwright.check import cmd_check
from odinson_switchwright.html_report import find_lines, render
from odinson_switchwright.workspace_read import _read


def test_check_lists_models_without_completions(tmp_path, monkeypatch, capsys):
    seen = []

    class Fake(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            body = json.dumps({"data": [{"id": "here"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    cfg = {"project": "p", "providers": {"a": {"type": "openai_compat", "api_key_env": "K",
                                               "base_url": f"http://127.0.0.1:{server.server_port}/v1"}},
           "models": [{"id": "x", "provider": "a", "model": "here"}, {"id": "y", "provider": "a", "model": "gone"}]}
    path = tmp_path / "c.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setenv("K", "synthetic-key")
    try:
        assert cmd_check(SimpleNamespace(config=path)) == 2
    finally:
        server.shutdown()
        server.server_close()
    out = capsys.readouterr().out
    assert "x: here - listed" in out and "y: gone - NOT LISTED" in out and "synthetic-key" not in out
    assert seen == [("/v1/models", "Bearer synthetic-key")]
    monkeypatch.delenv("K")
    assert cmd_check(SimpleNamespace(config=path)) == 2
    assert "K is not set" in capsys.readouterr().out


def test_html_report_highlights_quotes_and_escapes_everything():
    source = 'first\r\n<script>alert("x")</script> pool 5\r\nlast'
    rows = [("a.txt", "pool 5", "VERIFIED"), ("<img>", "made up", "NOT FOUND")]
    page = render("<b>q</b>", {"a.txt": source}, ["<step>"], "approve", "<review>", ["<notice>"], "<final>",
                  rows, "limit", str)
    for raw in ("<script", "<b>q", "<img", "<step>", "<review>", "<notice>", "<final>"):
        assert raw not in page
    assert 'id="a.txt-2" class="hit"' in page and 'href="#a.txt-2"' in page
    assert "1 of 2 quotes found" in page and "default-src 'none'" in page
    assert find_lines("a\nbb\ncc", "bb\ncc") == [2, 3]


def test_larger_limit_applies_only_when_asked(tmp_path):
    root = tmp_path / "workspace-text"
    root.mkdir()
    (root / "a.txt").write_text("x" * 5000, encoding="utf-8")
    with pytest.raises(ValueError):
        _read(root, root / "a.txt")
    assert len(_read(root, root / "a.txt", 16384)[0]) == 5000
