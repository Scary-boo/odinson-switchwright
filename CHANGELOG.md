# Changelog

## 0.4.0 (unreleased)
- Fix: an empty answer from Anthropic, Ollama or a command provider counted as success; all providers now report it and the next model is tried.
- Fix: `check` reported an Ollama model as missing when the config omitted `:latest`.
- New: `check` lists models for Anthropic providers.
- New: answers stopped at the output limit are flagged in the event log and in `run` and `collab` output; `chat` and `review` warn about them.
- Fix: a malformed Anthropic reply or junk token counts from a server crashed the call instead of being handled.
- Fix: a `command` provider without a valid `command` list now prints one line instead of a traceback.
- `review` retries once when the code check rejects a quote or finds none, telling the model which lines failed. The retry replaces the answer only if every quote passes, and the rejected quotes stay in the report.

## 0.3.1
- Fix: `review` failed after `init` with `unknown agent` once you had already approved the files; built-in agents are now used when a config names none.
- Fix: config mistakes and unknown agent names print one line instead of a traceback.
- Fix: redirected output on Windows no longer crashes on characters such as arrows.

## 0.3.0
- `review` uses fewer tokens: notes are no longer sent twice, and an independently approved answer whose quotes all check out skips the third call.
- Fix: prompt size was estimated from word count only, so logs and code could be routed to a model with too little context.
- New: `check` asks each provider for its model list, so a retired model is found before a run. No tokens used.
- New: `review --out name.html` writes a self-contained report that highlights each quote in its source file.
- `review` accepts larger files: 16 KB each, 24 KB in total (other file reads stay at 4 KB).
- `chat` prints a `switch:` line when a model fails and another is tried.
- `review` reads 1–5 individually approved workspace files, runs a multi-agent review, and checks quoted evidence against the approved files. It can save a Markdown report.
- New `demo/` shows evidence review of three synthetic incident files, with Nebius and local rehearsal configs.
- Examples: `ollama.json` (local model) and `nebius-failover.json` (injected primary failure, then `nebius-gpt-oss`; not yet run against Nebius).
- Failed calls now report the model's actual outcome. OpenAI-compatible replies with no answer content fail over instead of counting as successes.
- The file-read instructions no longer contain a sample filename that a small local model copied.
- New: `chat --allow-read-text` lets the model ask to read one `workspace-text` file; off by default, approved per read, at most 3 requests per message. Tested with the mock model only.
- New: `read-text` previews one bounded local workspace file after interactive approval. It does not call a provider or expose a tool to models.
- New: lasting memory. `memory add|list|forget`, and `/remember`, `/memory`, `/forget` in `chat`. Plain text file, written only on request.
- Fix: `chat` now counts history and notes in the context-size estimate used for routing.
- Docs: quick start with a virtual environment; feature table, offline install-and-try steps and clearer limitations.
- Tests: the `read-text` link guard is exercised even where symlinks cannot be created (simulated).

## 0.2.1
- New: `chat`, an interactive conversation with in-session history (not saved between sessions).

## 0.2.0
- **Renamed** PersonalAI to Odinson Switchwright (breaking): package and command `odinson-switchwright`, import `odinson_switchwright`, data directory `.odinson-switchwright/`, default config `odinson-switchwright.json`, environment variable `ODINSON_SWITCHWRIGHT_BUSY`.
- New: `init` writes an offline starter config; `--version`; a missing config prints a hint instead of a traceback.
- Fix: `__version__` reported 0.1.0 in the 0.1.1 release.
- Docs: comparison with personal AI assistants.

## 0.1.1
- Fix: the source distribution now includes `tests/conftest.py`, `benchmarks/`, `examples/`, `docs/` and the changelog, so the test suite runs from an unpacked sdist.
- Packaging: SPDX `license = "MIT"` with `license-files` (replaces the deprecated table form; needs setuptools>=77).
- CI: actions pinned to commit SHAs, `persist-credentials: false`, 15-minute timeout, Python 3.11 added to the matrix.
- Docs: README explains the `.personalai/` data directory and `data_dir`.
- Verified the test suite on Python 3.11 and 3.12 (Windows) in addition to 3.14; third-party licence statements in NOTICE re-checked.

## 0.1.0 (initial release)
- Router, executor (fallback, cooldown, escalation, cancellation), collaboration (propose / independent review / revise / reconcile, bounded help, file claims), usage store, approval gate, providers (openai_compat, anthropic, ollama, command, mock), CLI.
- Unknown token counts are `None`/`null`, not zero.
- Reproducible benchmark harness and verified-run records.
- Security review fixes: sanitised cooldowns, strict approvals, https + no redirects, atomic claims, fenced untrusted text.
