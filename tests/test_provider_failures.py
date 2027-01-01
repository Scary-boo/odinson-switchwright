"""Failure and cut-off behaviour of every provider, against a fake loopback server and real subprocesses."""
import io
import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from odinson_switchwright.cancel import CancelToken
from odinson_switchwright.cli import main
from odinson_switchwright.providers import ProviderError, Request, build_provider

HTTP_KINDS = ["openai_compat", "anthropic", "ollama"]


@pytest.fixture
def server():
    """Set `server.status`, `server.body` (bytes), `server.headers` and `server.delay`."""
    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            srv.hits.append(self.path)
            time.sleep(srv.delay)
            try:
                self.send_response(srv.status)
                for name, value in srv.headers.items():
                    self.send_header(name, value)
                if "Content-Length" not in srv.headers:
                    self.send_header("Content-Length", str(len(srv.body)))
                self.end_headers()
                self.wfile.write(srv.body)
            except OSError:          # the client gave up first
                pass

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.status, srv.body, srv.headers, srv.delay, srv.hits = 200, b"{}", {}, 0, []
    srv.url = f"http://127.0.0.1:{srv.server_port}"
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def call(kind, url, **kw):
    return build_provider("p", {"type": kind, "base_url": url, "api_key_env": None}).complete(Request("m", "hi", **kw))


def fails(kind, url, **kw):
    with pytest.raises(ProviderError) as err:
        call(kind, url, **kw)
    return err.value


@pytest.fixture(autouse=True)
def fake_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")


@pytest.mark.parametrize("kind", HTTP_KINDS)
@pytest.mark.parametrize("status, expected", [
    (400, "bad_request"), (401, "auth"), (403, "auth"), (404, "bad_request"), (413, "bad_request"),
    (429, "rate_limit"), (500, "transient"), (503, "transient"), (529, "transient"),
])
def test_http_status(kind, status, expected, server):
    server.status = status
    assert fails(kind, server.url).kind == expected


@pytest.mark.parametrize("kind", HTTP_KINDS)
@pytest.mark.parametrize("header, seconds", [("7", 7.0), ("999999", 3600.0), ("-5", 0.0), ("soon", None), ("nan", None)])
def test_retry_after(kind, header, seconds, server):
    server.status, server.headers = 429, {"Retry-After": header}
    assert fails(kind, server.url).retry_after == seconds


@pytest.mark.parametrize("kind", HTTP_KINDS)
def test_redirect_is_not_followed(kind, server):
    server.status, server.headers = 302, {"Location": server.url + "/elsewhere"}
    assert fails(kind, server.url).kind == "unavailable"
    assert len(server.hits) == 1


@pytest.mark.parametrize("kind", HTTP_KINDS)
@pytest.mark.parametrize("body", [b"", b"<html>oops</html>", b"[1]", b'"text"', b"\xff\xfe", b'{"half": '])
def test_unreadable_reply(kind, body, server):
    server.body = body
    assert fails(kind, server.url).kind == "transient"


@pytest.mark.parametrize("kind", HTTP_KINDS)
def test_connection_dropped_mid_reply(kind, server):
    server.headers, server.body = {"Content-Length": "500"}, b'{"a": 1'
    assert fails(kind, server.url).kind == "transient"


@pytest.mark.parametrize("kind", HTTP_KINDS)
def test_slow_server_times_out(kind, server):
    server.delay = 1.0
    assert fails(kind, server.url, timeout=0.2).kind == "transient"


@pytest.mark.parametrize("kind", HTTP_KINDS)
def test_nothing_listening(kind):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        # Keep the port bound (but not listening) so a parallel test cannot claim it.
        assert fails(kind, f"http://127.0.0.1:{port}", timeout=5).kind in ("unavailable", "transient")


@pytest.mark.parametrize("kind, body", [
    ("openai_compat", b'{}'),
    ("openai_compat", b'{"choices": []}'),
    ("openai_compat", b'{"choices": null}'),
    ("openai_compat", b'{"choices": [null]}'),
    ("openai_compat", b'{"choices": [{"message": null}]}'),
    ("openai_compat", b'{"choices": {"a": 1}}'),
    ("anthropic", b'{}'),
    ("anthropic", b'{"content": null}'),
    ("anthropic", b'{"content": "text"}'),
    ("anthropic", b'{"content": [null]}'),
    ("anthropic", b'{"content": [{"type": "text", "text": 5}]}'),
])
def test_wrong_shape(kind, body, server):
    server.body = body
    assert fails(kind, server.url).kind == "transient"


@pytest.mark.parametrize("kind, body", [
    ("openai_compat", b'{"choices": [{"message": {"content": "ok"}}], "usage": [1]}'),
    ("anthropic", b'{"content": [{"type": "text", "text": "ok"}], "usage": "n/a"}'),
])
def test_junk_usage_does_not_lose_a_good_answer(kind, body, server):
    server.body = body
    got = call(kind, server.url)
    assert got.text == "ok" and got.tokens_in is None


@pytest.mark.parametrize("kind, body", [
    ("openai_compat", b'{"choices": [{"message": {"content": null}, "finish_reason": "length"}]}'),
    ("anthropic", b'{"content": [{"type": "thinking"}], "stop_reason": "max_tokens"}'),
    ("ollama", b'{"response": "", "thinking": "hmm", "done_reason": "length"}'),
])
def test_cut_off_before_any_answer(kind, body, server):
    server.body = body
    err = fails(kind, server.url)
    assert err.kind == "empty_response" and "output limit" in err.message


def command(code, **cfg):
    return build_provider("p", {"type": "command", "command": [sys.executable, "-I", cfg.pop("script")], **cfg})


@pytest.mark.parametrize("source, expected", [
    ("import sys; sys.exit(3)", "transient"),
    ("import sys; sys.stderr.write('429 rate limit'); sys.exit(1)", "rate_limit"),
    ("print('   ')", "empty_response"),
    ("import time; time.sleep(5)", "transient"),
])
def test_command_failures(source, expected, tmp_path):
    script = tmp_path / "fake_cli.py"
    script.write_text(source, encoding="utf-8")
    with pytest.raises(ProviderError) as err:
        command(None, script=str(script)).complete(Request("m", "hi", timeout=2))
    assert err.value.kind == expected


def test_command_that_prints_only_stripped_footer_is_empty(tmp_path):
    script = tmp_path / "fake_cli.py"
    script.write_text("print('session: 123')", encoding="utf-8")
    with pytest.raises(ProviderError) as err:
        command(None, script=str(script), strip_regex=r"session: \d+").complete(Request("m", "hi"))
    assert err.value.kind == "empty_response"


def test_command_missing_executable_and_cancel(tmp_path):
    missing = build_provider("p", {"type": "command", "command": [str(tmp_path / "nope.exe")]})
    with pytest.raises(ProviderError) as err:
        missing.complete(Request("m", "hi"))
    assert err.value.kind == "unavailable"
    script = tmp_path / "fake_cli.py"
    script.write_text("import time; time.sleep(5)", encoding="utf-8")
    token = CancelToken()
    token.cancel("test")
    with pytest.raises(ProviderError) as err:
        command(None, script=str(script)).complete(Request("m", "hi", cancel=token))
    assert err.value.kind == "cancelled"


@pytest.mark.parametrize("kind, body", [
    ("openai_compat", b'{"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": "9", "completion_tokens": -1}}'),
    ("anthropic", b'{"content": [{"type": "text", "text": "ok"}], "usage": {"input_tokens": 1.5, "output_tokens": true}}'),
    ("ollama", b'{"response": "ok", "prompt_eval_count": "9", "eval_count": []}'),
])
def test_junk_token_counts_are_unknown(kind, body, server):
    server.body = body
    got = call(kind, server.url)
    assert (got.text, got.tokens_in, got.tokens_out) == ("ok", None, None)


@pytest.mark.parametrize("command_value", [None, "echo hi", [], [1]])
def test_bad_command_setting(command_value):
    with pytest.raises(ValueError, match="command"):
        build_provider("p", {"type": "command", "command": command_value})


@pytest.mark.parametrize("args, shown", [(["run", "hi"], '"truncated": true'), (["chat"], "cut off"),
                                         (["collab", "g", "--author", "a", "--reviewer", "b"], '"truncated": true')])
def test_cut_off_answers_are_visible(args, shown, server, tmp_path, monkeypatch, capsys):
    server.body = b'{"response": "half an ans", "done_reason": "length"}'
    config = tmp_path / "c.json"
    config.write_text(json.dumps({
        "providers": {"p": {"type": "ollama", "base_url": server.url}},
        "models": [{"id": "m", "provider": "p", "model": "m"}],
        "agents": [{"name": n, "role": n, "system": n} for n in ("a", "b")]}), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO("hi\n"))
    main(["--config", str(config), "--base-dir", str(tmp_path), *args])
    out = capsys.readouterr()
    assert shown in out.out + out.err
