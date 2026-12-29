# Demo: review an incident with checked quotes

Four synthetic files: an incident note, a deploy timeline, two configuration changes and a noisy service log. The first model is deliberately unreachable (port 9 on your own machine).

## Setup

From the repository root, in an activated virtual environment with Python 3.10+:

```text
python -m pip install .
cd demo
```

For Nebius, set `NEBIUS_API_KEY` in your shell. Check [Token Factory](https://docs.tokenfactory.nebius.com/) pricing first: the demo can incur charges. The Nebius path has been tested against a fake loopback server, not run live against Nebius.

For a local rehearsal, use `--config rehearsal.json` in the command below with an existing Ollama setup and `qwen2.5-coder:7b`. This config contains only Qwen because no non-Qwen model was installed on the rehearsal machine. To rehearse cross-family review, add a second installed Ollama model with a different `family` (for example `llama3:8b`, family `llama`).

## Check first

```text
odinson-switchwright --config nebius.json check
```

This only asks each provider for its model list, so it uses no tokens. `primary-down` should be unreachable (that is the injected failure); the three Nebius models should say `listed`.

## Run

```text
odinson-switchwright --config nebius.json review "What most likely caused the incident, and why is the earlier timeout change less likely?" --file incident.txt --file deploy.txt --file config.txt --file app.txt --out report.html
```

Answer `yes` for each file. Nothing is sent until all four are approved. Stderr shows the injected failure and model switch, then the proposal, review, and reconciliation (skipped when an independent reviewer approves and every quote checks out). The Nebius config has Qwen write the answer and NVIDIA Nemotron review it, with GPT-OSS as another fallback; the local config reports that its reviewer was not independent.

Stdout shows the final answer and which quotes were found. Exact matches verify that the quoted text exists, not that the conclusion is right. A verified quote can still support a wrong conclusion: in local rehearsals a small model missed the pool-size change and approved itself, and sometimes returned no evidence lines at all. The tool says which approved files have no verified quote. Model output can vary; a missing or altered quote yields exit 2. Open `report.html` in a browser: every found quote is highlighted in its source file, and missing quotes are red. Use a `.md` name for a Markdown report with source byte counts and hashes.

If any quote is not found, or there are none, the tool makes one more call that names the rejected lines. The new answer is used only if every quote passes; it is not reviewed again, and the first rejected quotes stay in the report.

In ten local rehearsals with `qwen2.5-coder:7b` ([record](../docs/verified-runs/quote-retry-local.md)), six passed first time, the retry rescued three of the other four, and one still failed.

For a retake, delete `.demo-data` in `demo/` to reset routing history and the failed primary's 10-minute cooldown. Choose another report path or pass `--force` to replace `report.html`.
