"""Shipped example configs load, and the failover example works against a fake loopback server."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from odinson_switchwright.cli import main
from odinson_switchwright.config import build_system, load_config

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.json")), ids=lambda p: p.name)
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
