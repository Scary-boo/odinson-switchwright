# PersonalAI

Provider-independent model routing and collaborating specialist agents. Python standard library only; no network calls unless you configure a provider.

**Status: early MVP (v0.1).** Routing, recovery, collaboration guard rails and cancellation are covered by 39 automated tests that use a mock provider. Mock results demonstrate the logic, not model quality.

## What it does
- **Routing:** each task (kind, complexity, importance, context size) is scored against every configured model on capability, speed, pace-aware usage headroom, observed reliability and resource cost. No vendor or model is preferred by default; lower usage is never treated as "better" by itself.
- **Recovery:** rate limits, auth errors and outages put the provider on a cooldown and fall back to the next candidate; transient errors retry once; a failed quality check *escalates* to a stronger model and never re-runs the one that failed.
- **Collaboration:** propose, then independent review (a different model family when one exists), revise, then coordinator reconciliation. Help requests are bounded, deduplicated and cannot be circular. File claims stop two agents writing the same path.
- **Safety:** approval gate denies publish/spend/destructive/system actions by default; metered billing needs opt-in; a resource guard keeps local models off while a game or other heavy process runs; command providers never use a shell and start hidden on Windows; cooperative cancellation kills child processes.
- **Records:** every route, call, error, cooldown, help request, review and approval is a JSON line in `.personalai/events.jsonl`; usage and context live in SQLite.

## Install and run
```
pip install -e .[dev]
pytest
personalai --config examples/personalai.example.json route "design a migration plan" --importance 0.8
```
Providers: `openai_compat`, `anthropic`, `ollama`, `command` (wrap any CLI), `mock`. API keys are read from environment variables named in the config, never stored.

## Limits (honest list)
- Model strength numbers in the config are your estimates; automatic calibration from outcomes is not built yet.
- Usage allowances are supplied by you (or a script); there is no automatic provider usage scraping.
- No streaming, tool-calling loop or web UI yet.

MIT licensed. See NOTICE.md.
