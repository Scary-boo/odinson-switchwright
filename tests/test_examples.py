"""Shipped example configs load, and the failover example works against a fake loopback server."""
import io
import json
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from odinson_switchwright.cli import main
from odinson_switchwright.config import build_system, load_config

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.mark.parametrize("path", sorted([*EXAMPLES.glob("*.json"), *(EXAMPLES.parent / "demo").glob("*.json")]), ids=lambda p: p.name)
def test_example_loads(path, tmp_path):
    build_system(load_config(path), base_dir=tmp_path)


def test_failover_example_reaches_the_second_provider(tmp_path, monkeypatch, capsys):
    seen = []

    class Fake(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(self.headers["Authorization"])
            self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps({"choices": [{"message": {"content": "FAKE-FALLBACK-REPLY"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cfg = load_config(EXAMPLES / "nebius-failover.json")
    cfg["providers"]["nebius"]["base_url"] = f"http://127.0.0.1:{server.server_port}/v1"
    (tmp_path / "c.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NEBIUS_API_KEY", "synthetic-key")
    try:
        assert main(["--config", "c.json", "run", "say hello"]) == 0
    finally:
        server.shutdown()
    assert "FAKE-FALLBACK-REPLY" in capsys.readouterr().out
    assert seen == ["Bearer synthetic-key"]


def test_demo_shows_the_switch_and_reads_only_after_approval(tmp_path, monkeypatch):
    bodies = []
    replies = ['{"tool": "read_text", "filename": "incident.txt"}', "FAKE-SUMMARY"]

    class Fake(BaseHTTPRequestHandler):
        def do_POST(self):
            bodies.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
            body = json.dumps({"choices": [{"message": {"content": replies.pop(0)}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    class Terminal(io.StringIO):
        def isatty(self):
            return True

    demo = EXAMPLES.parent / "demo"
    shutil.copytree(demo / "workspace-text", tmp_path / "workspace-text")
    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cfg = load_config(demo / "nebius.json")
    cfg["providers"]["nebius"]["base_url"] = f"http://127.0.0.1:{server.server_port}/v1"
    (tmp_path / "c.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NEBIUS_API_KEY", "synthetic-key")
    out, err = Terminal(), Terminal()
    monkeypatch.setattr(sys, "stdin", Terminal("Read incident.txt\nyes\n/exit\n"))
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    try:
        assert main(["--config", "c.json", "chat", "--allow-read-text"]) == 0
    finally:
        server.shutdown()
    assert "switch: primary-down unavailable -> nebius-llama" in err.getvalue()
    assert "checkout-api" not in bodies[0] and "checkout-api" in bodies[1]
    assert "FAKE-SUMMARY" in out.getvalue()
