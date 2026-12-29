"""Provider adapters. Only the standard library is required.

Providers: openai_compat (OpenAI, OpenRouter, vLLM, LM Studio, llama.cpp server, ...),
anthropic, ollama, command (wrap any CLI), and mock (deterministic, for tests/demos).
Errors are normalised to ProviderError.kind so the executor can decide what to do:
  empty_response | rate_limit | transient | unavailable | auth | bad_request
"""
from __future__ import annotations

import http.client
import math
import urllib.parse
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Optional


class ProviderError(Exception):
    def __init__(self, kind: str, message: str = "", retry_after: Optional[float] = None):
        super().__init__(f"{kind}: {message}")
        self.kind, self.message, self.retry_after = kind, message, retry_after


@dataclass
class Request:
    model: str
    prompt: str
    system: str = ""
    max_tokens: int = 1500
    temperature: float = 0.2
    timeout: float = 120.0
    meta: dict = field(default_factory=dict)
    cancel: object = None          # optional CancelToken


@dataclass
class Response:
    text: str
    served_model: str = ""
    tokens_in: Optional[int] = None      # None = the provider did not report it (unknown, not zero)
    tokens_out: Optional[int] = None
    latency: float = 0.0
    meta: dict = field(default_factory=dict)


def _answer(text, cut_off) -> tuple:
    """(text, meta) under one rule for every adapter: no text is a failure, and a cut-off answer is flagged."""
    if not isinstance(text, str) or not text.strip():
        raise ProviderError("empty_response", "no answer content" + (" (output limit reached)" if cut_off else ""))
    return text, ({"truncated": True} if cut_off else {})


def _count(usage, key) -> Optional[int]:
    """A token count, or None (unknown) when a server sends anything but a non-negative integer."""
    value = usage.get(key) if isinstance(usage, dict) else None
    return value if type(value) is int and value >= 0 else None


class _Cancelled(Exception):
    pass


def hidden_popen_kwargs() -> dict:
    """Run children without a console window and without stealing focus (Windows); no-op elsewhere."""
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0                                    # SW_HIDE
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) | 0x00004000   # + BELOW_NORMAL_PRIORITY_CLASS
    return {"startupinfo": si, "creationflags": flags}


def _kill(proc):
    try:
        proc.kill()
        proc.communicate(timeout=5)
    except Exception:
        pass


def _communicate(proc, stdin_text, timeout, cancel):
    """communicate() with a deadline that also honours a CancelToken (polled every 0.25 s)."""
    deadline = time.time() + timeout
    first = True
    while True:
        if cancel is not None and cancel.cancelled:
            raise _Cancelled()
        left = deadline - time.time()
        if left <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout)
        try:
            out, err = proc.communicate(stdin_text if first else None, timeout=min(0.25, left))
            return out, err
        except subprocess.TimeoutExpired:
            first = False


class Provider:
    name = "provider"

    def complete(self, req: Request) -> Response:   # pragma: no cover - interface
        raise NotImplementedError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: urllib would re-send Authorization / x-api-key to the new host."""

    def redirect_request(self, *a, **k):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)
_LOOPBACK = ("127.0.0.1", "localhost", "::1", "[::1]")


def _check_url(url: str):
    u = urllib.parse.urlparse(url)
    if u.scheme == "https" or (u.scheme == "http" and (u.hostname or "") in _LOOPBACK):
        return
    raise ProviderError("bad_request", "refusing non-https, non-loopback URL (keys would travel unencrypted)")


def _http_json(url: str, body: dict, headers: dict, timeout: float) -> dict:
    _check_url(url)
    data = json.dumps(body).encode("utf-8")
    r = urllib.request.Request(url, data, {"Content-Type": "application/json", **headers})
    try:
        with _OPENER.open(r, timeout=timeout) as resp:
            d = json.loads(resp.read().decode("utf-8"))
            if not isinstance(d, dict):
                raise ProviderError("transient", "unexpected response shape (not an object)")
            return d
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        ra = e.headers.get("Retry-After") if e.headers else None
        try:
            ra = float(ra) if ra else None
            if ra is not None and not math.isfinite(ra):
                ra = None
            if ra is not None:
                ra = max(0.0, min(ra, 3600.0))
        except ValueError:
            ra = None
        if e.code == 429:
            raise ProviderError("rate_limit", detail, ra)
        if e.code in (401, 403):
            raise ProviderError("auth", f"HTTP {e.code}")
        if 300 <= e.code < 400:
            raise ProviderError("unavailable", f"HTTP {e.code} redirect refused")
        if e.code in (400, 404, 413, 422):
            raise ProviderError("bad_request", f"HTTP {e.code} {detail}")
        raise ProviderError("transient", f"HTTP {e.code}")
    except urllib.error.URLError as e:
        raise ProviderError("unavailable", str(e.reason))
    except (TimeoutError, OSError, http.client.HTTPException) as e:
        raise ProviderError("transient", str(e))
    except ValueError as e:
        raise ProviderError("transient", f"bad JSON: {e}")


def _key(env_name: Optional[str]) -> str:
    if not env_name:
        return ""
    v = os.environ.get(env_name, "")
    if not v:
        raise ProviderError("auth", f"environment variable {env_name} is not set")
    return v


class OpenAICompatProvider(Provider):
    def __init__(self, name, base_url="https://api.openai.com/v1", api_key_env=None, headers=None):
        self.name, self.base_url, self.api_key_env, self.headers = name, base_url.rstrip("/"), api_key_env, headers or {}

    def complete(self, req: Request) -> Response:
        h = dict(self.headers)
        k = _key(self.api_key_env)
        if k:
            h["Authorization"] = "Bearer " + k
        msgs = ([{"role": "system", "content": req.system}] if req.system else []) + [{"role": "user", "content": req.prompt}]
        t0 = time.time()
        d = _http_json(self.base_url + "/chat/completions",
                       {"model": req.model, "messages": msgs, "max_tokens": req.max_tokens,
                        "temperature": req.temperature}, h, req.timeout)
        try:
            text = d["choices"][0]["message"].get("content")
            cut_off = d["choices"][0].get("finish_reason") == "length"
        except (AttributeError, KeyError, IndexError, TypeError):
            raise ProviderError("transient", "unexpected response shape")
        text, meta = _answer(text, cut_off)
        u = d.get("usage")
        return Response(text, d.get("model", req.model), _count(u, "prompt_tokens"), _count(u, "completion_tokens"),
                        time.time() - t0, meta)


class AnthropicProvider(Provider):
    def __init__(self, name, base_url="https://api.anthropic.com", api_key_env="ANTHROPIC_API_KEY"):
        self.name, self.base_url, self.api_key_env = name, base_url.rstrip("/"), api_key_env

    def complete(self, req: Request) -> Response:
        h = {"x-api-key": _key(self.api_key_env), "anthropic-version": "2023-06-01"}
        body = {"model": req.model, "max_tokens": req.max_tokens, "temperature": req.temperature,
                "messages": [{"role": "user", "content": req.prompt}]}
        if req.system:
            body["system"] = req.system
        t0 = time.time()
        d = _http_json(self.base_url + "/v1/messages", body, h, req.timeout)
        try:
            text = "".join(b.get("text") or "" for b in d["content"] if b.get("type") == "text")
        except (AttributeError, KeyError, TypeError):
            raise ProviderError("transient", "unexpected response shape")
        text, meta = _answer(text, d.get("stop_reason") == "max_tokens")
        u = d.get("usage")
        return Response(text, d.get("model", req.model), _count(u, "input_tokens"), _count(u, "output_tokens"),
                        time.time() - t0, meta)


class OllamaProvider(Provider):
    def __init__(self, name, base_url="http://127.0.0.1:11434", num_ctx=8192):
        self.name, self.base_url, self.num_ctx = name, base_url.rstrip("/"), num_ctx

    def complete(self, req: Request) -> Response:
        body = {"model": req.model, "prompt": req.prompt, "system": req.system, "stream": False,
                "options": {"temperature": req.temperature, "num_ctx": self.num_ctx, "num_predict": req.max_tokens}}
        t0 = time.time()
        d = _http_json(self.base_url + "/api/generate", body, {}, req.timeout)
        text, meta = _answer(d.get("response"), d.get("done_reason") == "length")
        return Response(text.strip(), d.get("model", req.model),
                        _count(d, "prompt_eval_count"), _count(d, "eval_count"), time.time() - t0, meta)


class CommandProvider(Provider):
    """Wrap any CLI that prints the completion on stdout.

    `command` is an argv list; the tokens {prompt}, {system}, {model} are substituted
    per argument (no shell is used). Set stdin=True to pipe the prompt instead.
    `strip_regex` removes trailing noise (e.g. a session-id footer) from stdout.
    """

    RATE_RE = re.compile(r"rate.?limit|\b429\b|usage limit|\bquota\b", re.I)
    MAX_ARG_CHARS = 24000          # longer prompts must use stdin=True (Windows command lines cap near 32k)
    SECRET_ENV = re.compile(r"(API_KEY|TOKEN|SECRET|PASSWORD)", re.I)

    def __init__(self, name, command, stdin=False, strip_regex=None, cwd=None, keep_env=()):
        self.name, self.command, self.stdin, self.cwd = name, list(command), stdin, cwd
        self.keep_env = set(keep_env)               # secret-looking env vars the CLI is allowed to see
        self.strip = re.compile(strip_regex, re.S) if strip_regex else None

    def complete(self, req: Request) -> Response:
        full = (req.system + "\n\n" + req.prompt).strip() if req.system and "{system}" not in " ".join(self.command) else req.prompt
        if not self.stdin and len(full) > self.MAX_ARG_CHARS:
            raise ProviderError("bad_request", "prompt too long for a command-line argument; set stdin=true")
        subs = {"{prompt}": full, "{system}": req.system, "{model}": req.model}
        pat = re.compile("|".join(re.escape(k) for k in subs))
        argv = [pat.sub(lambda m: subs[m.group(0)], a) for a in self.command]     # single pass: no re-expansion
        env = {k: v for k, v in os.environ.items() if k in self.keep_env or not self.SECRET_ENV.search(k)}
        t0 = time.time()
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE if self.stdin else subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    encoding="utf-8", errors="replace", cwd=self.cwd, env=env, **hidden_popen_kwargs())
        except OSError as e:
            if getattr(e, "winerror", None) == 206 or getattr(e, "errno", None) == 7:      # command line too long
                raise ProviderError("bad_request", "command line too long; set stdin=true")
            raise ProviderError("unavailable", str(e))
        try:
            out, err = _communicate(proc, full if self.stdin else None, req.timeout, req.cancel)
        except subprocess.TimeoutExpired:
            _kill(proc)
            raise ProviderError("transient", "command timed out")
        except _Cancelled:
            _kill(proc)
            raise ProviderError("cancelled", "cancelled by caller")
        if proc.returncode != 0:
            tail = (err or "")[-300:] or (out or "")[-300:]
            raise ProviderError("rate_limit" if self.RATE_RE.search(tail) else "transient",
                                f"exit {proc.returncode}: {tail}")
        meta = {}
        if self.strip:
            m = self.strip.search(out)
            if m:
                meta["stripped"] = m.group(0).strip()[:200]
            out = self.strip.sub("", out)
        _answer(out, False)
        return Response(out.strip(), req.model, None, None, time.time() - t0, meta)


class MockProvider(Provider):
    """Deterministic provider for tests and offline demos. Output is clearly synthetic."""

    def __init__(self, name, handler: Optional[Callable[[Request], str]] = None, failures=None, delay=0.0):
        self.name, self.handler, self.delay = name, handler, delay
        self.failures = list(failures or [])   # list of ProviderError, popped per call
        self.calls = []

    def complete(self, req: Request) -> Response:
        self.calls.append(req)
        if self.delay:
            time.sleep(self.delay)
        if self.failures:
            raise self.failures.pop(0)
        text = self.handler(req) if self.handler else self._default(req)
        return Response(text, req.model, len(req.prompt) // 4, len(text) // 4, 0.001)

    @staticmethod
    def _default(req: Request) -> str:
        """Echo the prompt. With read_text on, a message "read x.txt" demonstrates the tool offline."""
        if req.meta.get("read_text"):
            done = re.search(r"\nTool result \(read_text\): (.*)\nAssistant:\Z", req.prompt)
            if done:
                return f"[mock:{req.model}] read_text returned: {done.group(1)[:200]}"
            ask = re.search(r"(?:\A|\n|User: )read (\S+)(?:\nAssistant:)?\Z", req.prompt)
            if ask:
                return json.dumps({"tool": "read_text", "filename": ask.group(1)})
        return f"[mock:{req.model}] {req.prompt[:60]}"


def build_provider(name: str, cfg: dict) -> Provider:
    t = cfg.get("type")
    if t == "openai_compat":
        return OpenAICompatProvider(name, cfg.get("base_url", "https://api.openai.com/v1"),
                                    cfg.get("api_key_env"), cfg.get("headers"))
    if t == "anthropic":
        return AnthropicProvider(name, cfg.get("base_url", "https://api.anthropic.com"),
                                 cfg.get("api_key_env", "ANTHROPIC_API_KEY"))
    if t == "ollama":
        return OllamaProvider(name, cfg.get("base_url", "http://127.0.0.1:11434"), cfg.get("num_ctx", 8192))
    if t == "command":
        argv = cfg.get("command")
        if not (isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv)):
            raise ValueError(f'provider {name}: "command" must be a list of text values')
        return CommandProvider(name, cfg["command"], cfg.get("stdin", False), cfg.get("strip_regex"), cfg.get("cwd"),
                               cfg.get("keep_env", ()))
    if t == "mock":
        return MockProvider(name)
    raise ValueError(f"provider {name}: unknown type {t!r}")
