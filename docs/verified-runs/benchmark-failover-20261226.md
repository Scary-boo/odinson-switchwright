# Verified run: reproducible benchmark and live failover (2026-12-26)

Real model calls (not the mock provider) through the `command` provider, subscription billing, no metered spend.
Reproduce with `python benchmarks/run_benchmark.py --config <your config> --out results.json`.

## Benchmark (5 tasks x 2 models, 1 repetition, objective automatic checks)
| task | kind | sonnet (pass / s) | gpt-6.2-sol (pass / s) |
|---|---|---|---|
| exact-format | routine | pass / 32.26 | pass / 29.41 |
| arith-reasoning | general | pass / 25.11 | pass / 15.85 |
| code-palindrome | coding | pass / 13.45 | pass / 8.81 |
| security-review | security | pass / 10.06 | pass / 8.85 |
| structured-json | summarize | pass / 9.42 | pass / 8.25 |

Summary: {"sonnet": {"passed": 5, "of": 5, "mean_latency_s": 18.06, "local_resource_weight": 0.0, "billing": "subscription"}, "gpt-6.2-sol": {"passed": 5, "of": 5, "mean_latency_s": 14.23, "local_resource_weight": 0.0, "billing": "subscription"}}

**What this shows:** both models passed all 5 tasks, so these tasks do not separate the models. They prove the harness, the checks and the
call path work, not that either model is better. Latency includes about 8 s of CLI start-up per call, so it is not a pure model speed.
Token counts were not reported by the command provider and are recorded as **unknown (`None`)**, not zero. Local resource weight was 0.0
for both (cloud). A harder task set and repeated runs are needed before any quality ranking is drawn.

## Live failover
A deliberately broken top-ranked model (`flaky-top`, a command that does not exist) was added to the config.
- Run 1: router ranked `flaky-top` first -> `call_error kind=unavailable` -> provider cooldown (600 s) -> failover to `gpt-6.2-sol` -> reply `PONG`.
- Run 2 (new process, same data dir): `flaky-top` was skipped because the cooldown persisted; `gpt-6.2-sol` served directly.
Event logs: `failover-events.jsonl`. Token fields in the events are `null`.
