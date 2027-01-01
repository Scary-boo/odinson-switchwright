"""Shipped configs load, and the demos run against a fake loopback server."""
import hashlib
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
DEMO = EXAMPLES.parent / "demo"
QWEN = "Qwen/Qwen3-30B-A3B-Instruct-2507"
GPT_OSS = "openai/gpt-oss-120b"
NEMOTRON = "nvidia/Nemotron-3.5-Super-VL"
QUOTE = "Deploy 41: pool_size=5, request_timeout_ms=1500"
KEY = "synthetic-key"


@pytest.mark.parametrize("path", sorted([*EXAMPLES.glob("*.json"), *DEMO.glob("*.json")]), ids=lambda p: p.name)
def test_example_loads(path, tmp_path):
    build_system(load_config(path), base_dir=tmp_path)


@pytest.fixture
def loopback():
    seen = []

    def reply(request):
        return {"content": "FAKE-FALLBACK-REPLY"}

    class Fake(BaseHTTPRequestHandler):
        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((req, self.headers["Authorization"]))
            if self.path.startswith("/primary/"):
                self.send_response(302)  # redirects are refused, yielding `unavailable`
                self.end_headers()
                return
            body = json.dumps({"choices": [{"message": self.server.reply(req)}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Fake) as server:
        server.reply = reply
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield server, seen
        finally:
            server.shutdown()
            thread.join()


def test_failover_example_reaches_the_second_provider(tmp_path, monkeypatch, capsys, loopback):
    server, seen = loopback
    cfg = load_config(EXAMPLES / "nebius-failover.json")
    cfg["providers"]["nebius"]["base_url"] = f"http://127.0.0.1:{server.server_port}/v1"
    (tmp_path / "c.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NEBIUS_API_KEY", KEY)
    assert main(["--config", "c.json", "run", "say hello"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["text"] == "FAKE-FALLBACK-REPLY"
    assert result["model"] == "nebius-gpt-oss"
    assert [(req["model"], auth) for req, auth in seen] == [(GPT_OSS, f"Bearer {KEY}")]


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture
def demo_review(tmp_path, monkeypatch, loopback):
    server, seen = loopback
    shutil.copytree(DEMO / "workspace-text", tmp_path / "workspace-text")
    cfg = load_config(DEMO / "nebius.json")
    base_url = f"http://127.0.0.1:{server.server_port}"
    cfg["providers"]["primary"]["base_url"] = base_url + "/primary/v1"
    cfg["providers"]["nebius"]["base_url"] = base_url + "/v1"
    (tmp_path / "c.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NEBIUS_API_KEY", KEY)

    def run(typed, *extra, files=("incident.txt", "deploy.txt", "config.txt"), interactive=True):
        class Approvals(Terminal):
            def readline(self, *args):
                assert not seen, "a provider was contacted before all approvals"
                return super().readline(*args)

        out, err = Terminal(), Terminal()
        with monkeypatch.context() as mp:
            mp.setattr(sys, "stdin", (Approvals if interactive else io.StringIO)(typed))
            mp.setattr(sys, "stdout", out)
            mp.setattr(sys, "stderr", err)
            argv = ["--config", "c.json", "review", "What caused the incident?"]
            for name in files:
                argv += ["--file", name]
            rc = main(argv + list(extra))
        return rc, out.getvalue(), err.getvalue()

    return run, server, seen


def set_demo_reply(server, final):
    def reply(req):
        prompt = req["messages"][-1]["content"]
        if "As coordinator" in prompt:
            return {"content": final}
        if "Proposal to review" in prompt:
            return {"content": f"Timing fits.\nVERDICT: APPROVE\n{KEY}"}
        return {"content": "The pool shrank sharply."}

    server.reply = reply


def test_review_demo_different_families_progress_and_report(demo_review, tmp_path):
    run, server, seen = demo_review
    set_demo_reply(server, f'DECISION: pool size was the likely cause.\nEVIDENCE config.txt: "{QUOTE}"')
    rc, out, err = run("yes\nyes\nyes\n", "--out", "report.md")
    assert rc == 0
    assert err.count("send its content to the model provider(s)") == 3
    assert "switch: primary-down unavailable -> nebius-qwen" in err
    assert "proposal: analyst / nebius-qwen" in err
    assert "review: skeptic / nebius-nemotron" in err
    assert "reconcile: lead / nebius-qwen" in err
    assert [req["model"] for req, _ in seen] == ["unreachable", QWEN, NEMOTRON, QWEN]
    assert all(auth == f"Bearer {KEY}" for _, auth in seen[1:])
    for req, _ in seen:
        prompt = req["messages"][-1]["content"]
        assert "<<<incident.txt" in prompt and "<<<deploy.txt" in prompt and "<<<config.txt" in prompt
        assert "checkout-api" in prompt and QUOTE in prompt
    assert "VERIFIED: config.txt" in out and "not that the conclusion is right" in out
    assert "could not run on a different" not in err
    path = tmp_path / "report.md"
    report = path.read_text(encoding="utf-8")
    for filename in ("incident.txt", "deploy.txt", "config.txt"):
        raw = (tmp_path / "workspace-text" / filename).read_bytes()
        assert f"{filename}: {len(raw)} bytes, SHA-256 `{hashlib.sha256(raw).hexdigest()}`" in report
    for expected in ("What caused the incident?", "Timing fits.", "Verdict: APPROVE", "DECISION:",
                     "switch: primary-down unavailable", "| VERIFIED |", NEMOTRON):
        assert expected in report
    assert KEY not in report and "[REDACTED]" in report
    seen.clear()
    assert run("", "--out", "report.md")[0] == 1
    assert not seen and path.read_text(encoding="utf-8") == report
    set_demo_reply(server, "Replaced final answer.")
    assert run("yes\nyes\nyes\n", "--out", "report.md", "--force")[0] == 2
    assert "Replaced final answer." in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("typed,files,reason", [
    ("yes\nno\n", ("incident.txt", "config.txt"), "not approved"),
    ("yes\n", ("incident.txt", "../config.txt"), "simple .txt filename"),
    ("yes             yes\n", ("incident.txt", "config.txt"), "not approved"),
    ("", (), "1 to 5 --file"),
    ("", ("incident.txt",) * 6, "1 to 5 --file"),
])
def test_review_approval_failure_sends_zero_requests(demo_review, typed, files, reason):
    run, _, seen = demo_review
    rc, _, err = run(typed, files=files)
    assert rc == 1 and reason in err and not seen


def test_review_noninteractive_sends_zero_requests(demo_review):
    run, _, seen = demo_review
    rc, _, err = run("yes\nyes\nyes\n", interactive=False)
    assert rc == 1 and "not approved" in err and not seen


@pytest.mark.parametrize("final,expected", [
    ('EVIDENCE config.txt: "Fabricated configuration value"', "NOT FOUND: config.txt"),
    ("No citations in this answer.", "No EVIDENCE lines found."),
])
def test_review_unverified_and_no_evidence_exit_two(demo_review, final, expected):
    run, server, _ = demo_review
    set_demo_reply(server, final)
    rc, out, _ = run("yes\nyes\nyes\n")
    assert rc == 2 and expected in out


@pytest.mark.parametrize("content", [{}, {"content": None}, {"content": "   \n"}])
def test_review_reasoning_only_response_falls_back(demo_review, content):
    run, server, seen = demo_review
    set_demo_reply(server, f'EVIDENCE config.txt: "{QUOTE}"')
    reply = server.reply
    server.reply = lambda req: {"reasoning_content": "not a final answer", **content} if req["model"] == NEMOTRON else reply(req)
    rc, out, err = run("yes\nyes\nyes\n")
    assert rc == 0 and "VERIFIED" in out
    assert [req["model"] for req, _ in seen].count(NEMOTRON) == 1
    assert "switch: nebius-nemotron empty_response -> nebius-gpt-oss" in err
    assert "review: skeptic / nebius-gpt-oss" in err
