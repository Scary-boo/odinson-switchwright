"""One contract for every provider type, run over real loopback HTTP and a real subprocess."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from odinson_switchwright.check import cmd_check
from odinson_switchwright.executor import Executor
from odinson_switchwright.models import ModelSpec, TaskProfile
from odinson_switchwright.providers import ProviderError, Request, build_provider
from odinson_switchwright.resources import ResourceGuard
from odinson_switchwright.router import Policy, Router


@pytest.fixture
def server():
    """A fake model API on a free loopback port. Set `server.reply`; unknown paths get 404."""
    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def _send(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            body = srv.reply.get(self.path.split("?")[0])
            data = json.dumps(body).encode()
            self.send_response(200 if body is not None else 404)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _send

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.reply, srv.url = {}, f"http://127.0.0.1:{srv.server_port}"
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def reply_for(kind, text, cut=False):
    """The same answer in each API's own shape."""
    if kind == "openai_compat":
        return "/chat/completions", {"choices": [{"message": {"content": text},
                                                  "finish_reason": "length" if cut else "stop"}]}
    if kind == "anthropic":
        return "/v1/messages", {"content": [{"type": "text", "text": text}],
                                "stop_reason": "max_tokens" if cut else "end_turn"}
    return "/api/generate", {"response": text, "done_reason": "length" if cut else "stop"}


def adapter(kind, server, monkeypatch):
    monkeypatch.setenv("FAKE_KEY", "not-a-real-key")
    return build_provider("p", {"type": kind, "base_url": server.url, "api_key_env": "FAKE_KEY"})


HTTP_KINDS = ["openai_compat", "anthropic", "ollama"]


@pytest.mark.parametrize("kind", HTTP_KINDS)
def test_answer_and_cut_off_flag(kind, server, monkeypatch):
    for cut in (False, True):
        server.reply = dict([reply_for(kind, "hello", cut)])
        got = adapter(kind, server, monkeypatch).complete(Request("m", "hi"))
        assert got.text == "hello" and bool(got.meta.get("truncated")) is cut


@pytest.mark.parametrize("kind", HTTP_KINDS)
@pytest.mark.parametrize("text", ["", "  \n", None])
def test_no_answer_is_an_error_not_an_empty_success(kind, text, server, monkeypatch):
    server.reply = dict([reply_for(kind, text)])
    with pytest.raises(ProviderError) as err:
        adapter(kind, server, monkeypatch).complete(Request("m", "hi"))
    assert err.value.kind == "empty_response"


def test_silent_command_is_an_error_too():
    silent = build_provider("p", {"type": "command", "command": [sys.executable, "-I", "-c", ""]})
    with pytest.raises(ProviderError) as err:
        silent.complete(Request("m", "hi"))
    assert err.value.kind == "empty_response"


def test_cut_off_reaches_the_caller(server, monkeypatch, usage, events):
    server.reply = dict([reply_for("ollama", "half an ans", cut=True)])
    router = Router([ModelSpec("m", "p", "m", "f", {"general": .9}, 8000, .5, .5, "free", True)],
                    usage, ResourceGuard(), Policy())
    result = Executor(router, {"p": adapter("ollama", server, monkeypatch)}, usage, events).call(TaskProfile(), "hi")
    assert result.ok and result.truncated


@pytest.mark.parametrize("kind, path, listing, wanted, status", [
    ("ollama", "/api/tags", {"models": [{"name": "llama3:latest"}]}, "llama3", "listed"),
    ("ollama", "/api/tags", {"models": [{"name": "llama3:8b"}]}, "llama3", "NOT LISTED"),
    ("anthropic", "/v1/models", {"data": [{"id": "claude-x"}]}, "claude-x", "listed"),
    ("anthropic", "/v1/models", {"data": [{"id": "claude-x"}]}, "gone", "NOT LISTED"),
])
def test_check_lists_models(kind, path, listing, wanted, status, server, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("FAKE_KEY", "not-a-real-key")
    server.reply = {path: listing}
    config = tmp_path / "c.json"
    config.write_text(json.dumps({
        "providers": {"p": {"type": kind, "base_url": server.url, "api_key_env": "FAKE_KEY"}},
        "models": [{"id": "m", "provider": "p", "model": wanted}]}), encoding="utf-8")
    code = cmd_check(type("Args", (), {"config": str(config)}))
    assert capsys.readouterr().out.strip().endswith(status)
    assert code == (0 if status == "listed" else 2)
