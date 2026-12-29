"""Command line: route (dry run), run, collaborate, report."""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

from . import __version__
from .agents import UnknownAgent
from .approvals import console_ask
from .classify import classify
from .config import build_system, load_config
from .events import EventLog
from .memory import Memory
from .read_tool import MAX_REQUESTS, SYSTEM, requested_file, run_request
from .check import cmd_check
from .review import cmd_review
from .workspace_read import cmd_read_text


def _load(args):
    cfg = load_config(args.config)
    return build_system(cfg, base_dir=args.base_dir, ask=console_ask)


STARTER = {
    "data_dir": ".odinson-switchwright",
    "providers": {"demo": {"type": "mock"}},
    "models": [{"id": "demo", "provider": "demo", "model": "demo", "family": "demo"}],
}


def cmd_init(args):
    """Write a starter config that runs offline; never overwrite an existing one."""
    try:
        with open(args.config, "x", encoding="utf-8") as fh:
            json.dump(STARTER, fh, indent=2)
    except FileExistsError:
        print(f"{args.config} already exists; left unchanged", file=sys.stderr)
        return 1
    print(f"Wrote {args.config} with an offline mock model. Try: odinson-switchwright route \"fix a bug\"")
    return 0


def _memory(args):
    cfg = load_config(args.config)
    return Memory(Path(args.base_dir) / cfg.get("data_dir", ".odinson-switchwright") / "memory.txt")


def _memory_action(mem, action, value=""):
    """Shared by the `memory` command and chat's slash commands."""
    try:
        if action == "add":
            print(f"Saved note {mem.add(value)}.")
        elif action == "forget":
            print(f"Forgot: {mem.forget(int(value))}")
        else:
            for i, note in enumerate(mem.notes(), 1):
                print(f"{i}. {note}")
            print(f"File: {mem.path.resolve()}", file=sys.stderr)
    except (ValueError, OSError) as e:
        print(f"memory: {e}", file=sys.stderr)
        return 1
    return 0


def cmd_memory(args):
    return _memory_action(_memory(args), args.action, " ".join(args.value))


def cmd_route(args):
    s = _load(args)
    t = classify(args.task, kind=args.kind, complexity=args.complexity, importance=args.importance)
    print(json.dumps(s.router.decide(t).explain(), indent=2))


def cmd_run(args):
    s = _load(args)
    t = classify(args.task, kind=args.kind, complexity=args.complexity, importance=args.importance)
    r = s.executor.call(t, args.task, label="cli")
    print(json.dumps({"ok": r.ok, "model": r.model_id, "served": r.served_model, "attempts": r.attempts,
                      "text": r.text, "error": r.error, "truncated": r.truncated}, indent=2))
    return 0 if r.ok else 1


HISTORY_CHARS = 8000  # ponytail: newest turns by size; no summarising or saved sessions yet


def _ask(s, line, prompt, allow_read):
    """One answer to one user message, serving approved read_text requests if enabled."""
    base = classify(line)
    for used in range(MAX_REQUESTS + 1):
        task = replace(base, context_tokens=max(base.context_tokens, len(prompt) // 3))
        r = s.executor.call(task, prompt, SYSTEM if allow_read else "", label="chat",
                            meta={"read_text": True} if allow_read else None)
        name = requested_file(r.text) if allow_read and r.ok else None
        if name is None:
            return r
        _show_takeover(r)
        if used == MAX_REQUESTS:
            return replace(r, ok=False, error="too many tool requests for one message")
        result = run_request(name)
        prompt = prompt.removesuffix("\nAssistant:") + (
            f"\nAssistant: {r.text.strip()}\nTool result (read_text): {result}\nAssistant:")


def _show_takeover(r):
    """Say so when a model failed and another was tried, so a switch is never silent."""
    failed = [f"{a['model']} {a['outcome']}" for a in r.attempts if a["outcome"] != "ok"]
    if failed:
        print(f"switch: {', '.join(failed)}" + (f" -> {r.model_id}" if r.ok else ""), file=sys.stderr)


def cmd_chat(args):
    """Interactive conversation. History lives only in this process; notes persist on request."""
    s = _load(args)
    mem = _memory(args)
    history = []
    print("Type /exit to quit, /remember <note>, /memory, /forget <number>.", file=sys.stderr)
    while True:
        try:
            line = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0
        if line in ("/exit", "/quit"):
            return 0
        if not line:
            continue
        word, _, rest = line.partition(" ")
        if word in ("/remember", "/memory", "/forget"):
            _memory_action(mem, {"/remember": "add", "/forget": "forget"}.get(word, "list"), rest)
            continue
        history.append(f"User: {line}")
        while len(history) > 1 and sum(map(len, history)) > HISTORY_CHARS:
            history.pop(0)
        prompt = "\n".join(history) + "\nAssistant:" if len(history) > 1 else line
        try:
            prompt = mem.prompt_block() + prompt
        except (ValueError, OSError) as e:
            print(f"memory not used: {e}", file=sys.stderr)
        r = _ask(s, line, prompt, args.allow_read_text)
        _show_takeover(r)
        if r.truncated:
            print("warning: this answer was cut off at the output limit", file=sys.stderr)
        if r.ok:
            history.append(f"Assistant: {r.text}")
            print(f"[{r.model_id}] {r.text}")
        else:
            history.pop()
            print(f"error: {r.error}", file=sys.stderr)


def cmd_collab(args):
    s = _load(args)
    r = s.orchestrator.collaborate(args.goal, args.author, args.reviewer, args.coordinator, kind=args.kind)
    print(json.dumps({"ok": r.ok, "verdict": r.review_verdict, "models": r.models_used(), "families": r.families_used(),
                      "steps": [{"step": x.step, "agent": x.agent, "model": x.model, "family": x.family,
                                 "truncated": x.truncated} for x in r.steps],
                      "final": r.final}, indent=2))
    return 0 if r.ok else 1


def cmd_report(args):
    s = _load(args)
    print(json.dumps({"usage": s.usage.summary(),
                      "events": len(EventLog.read(s.events.path))}, indent=2))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="odinson-switchwright")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument("--config", default="odinson-switchwright.json")
    ap.add_argument("--base-dir", default=".")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("route", cmd_route), ("run", cmd_run)):
        p = sub.add_parser(name)
        p.add_argument("task")
        p.add_argument("--kind"); p.add_argument("--complexity", type=float); p.add_argument("--importance", type=float)
        p.set_defaults(fn=fn)
    p = sub.add_parser("chat", help="interactive conversation"); p.set_defaults(fn=cmd_chat)
    p.add_argument("--allow-read-text", action="store_true",
                   help="let the model ask to read workspace-text/*.txt; you approve each read")
    p = sub.add_parser("memory", help="list, add or forget lasting notes used by chat")
    p.add_argument("action", nargs="?", choices=("list", "add", "forget"), default="list")
    p.add_argument("value", nargs="*"); p.set_defaults(fn=cmd_memory)
    p = sub.add_parser("collab")
    p.add_argument("goal"); p.add_argument("--author", required=True); p.add_argument("--reviewer", required=True)
    p.add_argument("--coordinator"); p.add_argument("--kind", default="general")
    p.set_defaults(fn=cmd_collab)
    p = sub.add_parser("review", help="review approved workspace files and check evidence quotes")
    p.add_argument("question"); p.add_argument("--file", action="append", default=[])
    p.add_argument("--author", default="analyst"); p.add_argument("--reviewer", default="skeptic")
    p.add_argument("--coordinator", default="lead"); p.add_argument("--out", type=Path)
    p.add_argument("--force", action="store_true"); p.set_defaults(fn=cmd_review)
    p = sub.add_parser("report"); p.set_defaults(fn=cmd_report)
    p = sub.add_parser("check", help="see whether configured models are reachable and listed (no tokens used)")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("init", help="write an offline starter config"); p.set_defaults(fn=cmd_init)
    p = sub.add_parser("read-text", help="approve and preview one local workspace text file")
    p.add_argument("filename")
    p.set_defaults(fn=cmd_read_text)
    # A redirected Windows stream uses a legacy code page; print an escape instead of crashing.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    args = ap.parse_args(argv)
    if args.cmd not in ("init", "read-text") and not os.path.isfile(args.config):
        print(f"No config at {args.config}. Run: odinson-switchwright init", file=sys.stderr)
        return 1 if args.cmd == "review" else 2
    try:
        return args.fn(args) or 0
    except (ValueError, OSError, UnknownAgent) as exc:
        print(f"{args.cmd}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
