"""Review approved workspace files and verify exact quotes without a model."""
from __future__ import annotations

import hashlib
import os
import re
import sys
from html import escape
from textwrap import indent

from .approvals import console_ask
from .collab import fence
from .config import build_system, load_config
from .html_report import render
from .workspace_read import read_with_approval

EVIDENCE = re.compile(r'EVIDENCE ([^:\s]+): "(.*)"')
LIMITATION = "Verification proves the quote exists in the approved file, not that the conclusion is right."
NO_EVIDENCE = "No EVIDENCE lines found."
MAX_FILE, MAX_TOTAL = 16384, 24576


def _evidence(final, sources):
    rows = []
    for line in final.replace("\r\n", "\n").split("\n"):
        # Models often bullet, number or embolden these lines; a skipped line would hide a bad quote.
        line = re.sub(r"^(?:[-*+>]\s+|\d+[.)]\s+)+", "", line.strip()).replace("**", "").strip("`")
        if not re.search(r"EVIDENCE [^\s:]+:", line):
            continue
        m = EVIDENCE.fullmatch(line)
        # A citation inside a sentence is checked on its own; anything unparsable stays NOT FOUND.
        cited = [m.groups()] if m else re.findall(r'EVIDENCE ([^\s:]+): "(.+?)"(?=[\s).,;`]|$)', line)
        for name, quote in cited or [("", line)]:
            quote = quote.strip()
            found = sum(not c.isspace() for c in quote) >= 8 and quote in sources.get(name, "").replace("\r\n", "\n")
            rows.append((name, quote, "VERIFIED" if found else "NOT FOUND"))
    return rows


def _switches(step):
    for i, a in enumerate(step.attempts):
        if a["outcome"] != "ok":
            target = step.attempts[i + 1]["model"] if i + 1 < len(step.attempts) else "none"
            yield f"switch: {a['model']} {a['outcome']} -> {target}"


def _step_text(s):
    served = f" ({s.served})" if s.served and s.served != s.model else ""
    return f"{s.step}: {s.agent} / {s.model or 'no model'}{served} / {s.family or 'no family'}" + (
        " [failed]" if not s.ok else "")


def _progress(step):
    cut = [f"warning: the {step.step} answer was cut off at the output limit"] if step.truncated else []
    print(_step_text(step), *_switches(step), *cut, sep="\n", file=sys.stderr, flush=True)


def _redactor(cfg):
    # Only report selected fields, never raw config, headers or provider error bodies.
    keys = set()
    for provider in cfg.get("providers", {}).values():
        env = provider.get("api_key_env", "ANTHROPIC_API_KEY" if provider.get("type") == "anthropic" else "")
        if env:
            keys.add(os.environ.get(env, ""))
        for name, value in (provider.get("headers") or {}).items():
            if name.lower() == "authorization":
                keys.add(value.split(maxsplit=1)[-1] if value.strip() else "")
            keys.add(value)
    keys.discard("")
    pattern = re.compile("|".join(re.escape(k) for k in sorted(keys, key=len, reverse=True))) if keys else None
    return (lambda text: pattern.sub("[REDACTED]", text)) if pattern else str


def _report(question, files, result, review, notices, rows, redact):
    def block(text):
        return indent(redact(text), "    ")

    def cell(text):
        return escape(redact(text)).replace("|", "&#124;")

    lines = ["# Evidence review", "", "## Question", "", block(question), "", "## Files read", ""]
    lines += [f"- {cell(name)}: {size} bytes, SHA-256 `{digest}`" for name, size, digest in files]
    lines += ["", "## Steps", ""]
    for s in result.steps:
        lines.append(f"- {cell(_step_text(s))}")
        lines.extend(f"  - {cell(switch)}" for switch in _switches(s))
    lines += ["", "## Reviewer", "", f"Verdict: {result.review_verdict}", "", block(review.text) if review.ok else "No review obtained."]
    for notice in notices:
        lines += ["", notice]
    lines += ["", "## Final answer", "", block(result.final), "", "## Evidence", "", LIMITATION, ""]
    if rows:
        lines += ["| File | Quote | Result |", "| --- | --- | --- |"]
        lines.extend(f"| {cell(name)} | {cell(quote)} | {status} |" for name, quote, status in rows)
    else:
        lines.append(NO_EVIDENCE)
    return "\n".join(lines) + "\n"


def cmd_review(args):
    try:
        if not 1 <= len(args.file) <= 5:
            raise ValueError("specify 1 to 5 --file options")
        if args.out is not None and not args.force and (args.out.exists() or args.out.is_symlink()):
            raise FileExistsError(f"{args.out} already exists; use --force to overwrite")
        sources, files = {}, []
        for name in args.file:
            text, raw = read_with_approval(name, "Read {path} and send its content to the model provider(s)?",
                                           with_bytes=True, max_bytes=MAX_FILE)
            if sum(size for _, size, _ in files) + len(raw) > MAX_TOTAL:
                raise ValueError(f"approved files exceed {MAX_TOTAL} bytes in total")
            sources[name] = text
            files.append((name, len(raw), hashlib.sha256(raw).hexdigest()))

        cfg = load_config(args.config)
        system = build_system(cfg, base_dir=args.base_dir, ask=console_ask, ephemeral_context=True)
        agents = (args.author, args.reviewer, args.coordinator)
        for agent in agents:
            system.registry.get(agent)
        goal = (f"Question: {args.question}\n\nUse only the approved sources below. Support each claim with "
                'a separate line formatted exactly as EVIDENCE <filename>: "<exact text copied from that file>". '
                "Copy a single-line quote with at least 8 non-space characters; do not paraphrase. "
                "Preserve these evidence lines in the final answer. Distinguish inference from fact. Check every source before concluding, and compare changed values.\n\n"
                + "\n\n".join(fence(name, text) for name, text in sources.items()))
        def quotes_hold(text):
            found = _evidence(text, sources)
            return bool(found) and all(status == "VERIFIED" for _, _, status in found)

        result = system.orchestrator.collaborate(goal, *agents, on_step=_progress, share_notes=False,
                                                 accept=quotes_hold,
                                                 final_instruction="Include at least one EVIDENCE line per source you "
                                                 'rely on, exactly as EVIDENCE <filename>: "<copied text>", '
                                                 "each on its own line.")
        if not result.ok:
            raise ValueError(result.error)
        review = next(s for s in reversed(result.steps) if s.step == "review")
        notices = []
        if not review.ok or review.family == result.steps[0].family:
            notices.append("The reviewer could not run on a different model family.")
        if result.reconcile_skipped:
            print("reconcile: skipped (independent reviewer approved and every quote checked out)", file=sys.stderr)
        elif not result.reconciled:
            notices.append("Coordinator failed; showing the last author answer.")
        for notice in notices:
            print(notice, file=sys.stderr)
        rows = _evidence(result.final, sources)
        bad = [f'{name}: "{quote}"' if name else quote for name, quote, status in rows if status != "VERIFIED"]
        if bad or not rows:
            # One retry, told exactly what the code check rejected. It replaces the answer only if every quote holds.
            problem = "Rejected:\n" + "\n".join(bad) if bad else "It contained no EVIDENCE lines."
            ok, step = system.orchestrator.run_agent(
                args.author, f"{goal}\n\nYour answer failed the automatic quote check.\n{fence('answer', result.final)}\n\n"
                f"{fence('problem', problem)}\n\nRewrite the answer. Copy every quote exactly from a source, and drop "
                "any claim you cannot quote.", step="repair", share_notes=False)
            result.steps.append(step)
            _progress(step)
            retry = _evidence(step.text, sources) if ok else []
            fixed = bool(retry) and all(status == "VERIFIED" for _, _, status in retry)
            notices.append(f"The first answer failed the quote check ({'; '.join(bad) or 'no EVIDENCE lines'}). "
                           + ("One retry passed it; the retried answer was not reviewed again." if fixed
                              else "One retry did not pass either, so the first answer is shown."))
            print(notices[-1], file=sys.stderr)
            if fixed:
                result.final, rows = step.text, retry
        # Real quotes can still miss the file that matters, so say which approved files were never quoted.
        unused = [n for n in sources if not any(name == n and status == "VERIFIED" for name, _, status in rows)]
        if unused:
            notices.append("Approved files with no verified quote: " + ", ".join(unused))
            print(notices[-1], file=sys.stderr)
        print(result.final)
        print(f"\nEvidence:\n{LIMITATION}")
        for name, quote, status in rows:
            print(f'{status}: {name + ": " if name else ""}"{quote}"')
        if not rows:
            print(NO_EVIDENCE)
        if args.out is not None:
            if args.out.suffix.lower() in (".html", ".htm"):
                steps = [line for s in result.steps for line in (_step_text(s), *_switches(s))]
                if result.reconcile_skipped:
                    steps.append("reconcile: skipped (approved, every quote checked out)")
                report = render(args.question, sources, steps, result.review_verdict,
                                review.text if review.ok else "No review obtained.", notices, result.final,
                                rows, LIMITATION, _redactor(cfg))
            else:
                report = _report(args.question, files, result, review, notices, rows, _redactor(cfg))
            with args.out.open("w" if args.force else "x", encoding="utf-8", newline="\n") as fh:
                fh.write(report)
        return 0 if rows and all(status == "VERIFIED" for _, _, status in rows) else 2
    except (ValueError, KeyError, OSError) as exc:
        print(f"review: {exc}", file=sys.stderr)
        return 1
