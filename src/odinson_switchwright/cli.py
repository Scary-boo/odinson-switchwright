"""Command line: route (dry run), run, collaborate, report."""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .approvals import console_ask
from .classify import classify
from .config import build_system, load_config
from .events import EventLog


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


def cmd_route(args):
    s = _load(args)
    t = classify(args.task, kind=args.kind, complexity=args.complexity, importance=args.importance)
    print(json.dumps(s.router.decide(t).explain(), indent=2))


def cmd_run(args):
    s = _load(args)
    t = classify(args.task, kind=args.kind, complexity=args.complexity, importance=args.importance)
    r = s.executor.call(t, args.task, label="cli")
    print(json.dumps({"ok": r.ok, "model": r.model_id, "served": r.served_model, "attempts": r.attempts,
                      "text": r.text, "error": r.error}, indent=2))
    return 0 if r.ok else 1


HISTORY_CHARS = 8000  # ponytail: newest turns by size; no summarising or saved sessions yet


def cmd_chat(args):
    """Interactive conversation; history lives only in this process."""
    s = _load(args)
    history = []
    print("Type /exit to quit.", file=sys.stderr)
    while True:
        try:
            line = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0
        if line in ("/exit", "/quit"):
            return 0
        if not line:
            continue
        history.append(f"User: {line}")
        while len(history) > 1 and sum(map(len, history)) > HISTORY_CHARS:
            history.pop(0)
        prompt = "\n".join(history) + "\nAssistant:" if len(history) > 1 else line
        r = s.executor.call(classify(line), prompt, label="chat")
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
                      "steps": [{"step": x.step, "agent": x.agent, "model": x.model, "family": x.family} for x in r.steps],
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
    p = sub.add_parser("collab")
    p.add_argument("goal"); p.add_argument("--author", required=True); p.add_argument("--reviewer", required=True)
    p.add_argument("--coordinator"); p.add_argument("--kind", default="general")
    p.set_defaults(fn=cmd_collab)
    p = sub.add_parser("report"); p.set_defaults(fn=cmd_report)
    p = sub.add_parser("init", help="write an offline starter config"); p.set_defaults(fn=cmd_init)
    args = ap.parse_args(argv)
    if args.cmd != "init" and not os.path.isfile(args.config):
        print(f"No config at {args.config}. Run: odinson-switchwright init", file=sys.stderr)
        return 2
    return args.fn(args) or 0


if __name__ == "__main__":
    sys.exit(main())
