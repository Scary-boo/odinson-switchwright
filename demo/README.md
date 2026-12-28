# Demo: review an incident with checked quotes

Three synthetic files describe a checkout incident, the deploy timeline, and two configuration changes. The first model is deliberately unreachable (port 9 on your own machine).

## Setup

From the repository root, in an activated virtual environment with Python 3.10+:

```text
python -m pip install .
cd demo
```

For Nebius, set `NEBIUS_API_KEY` in your shell. Check [Token Factory](https://docs.tokenfactory.nebius.com/) pricing first: the demo can incur charges. The Nebius path has been tested against a fake loopback server, not run live against Nebius.

For a local rehearsal, use `--config rehearsal.json` in the command below with an existing Ollama setup and `qwen2.5-coder:7b`. This config contains only Qwen because no non-Qwen model was installed on the rehearsal machine. To rehearse cross-family review, add a second installed Ollama model with a different `family` (for example `llama3:8b`, family `llama`).

## Run

```text
odinson-switchwright --config nebius.json review "What most likely caused the incident, and why is the earlier timeout change less likely?" --file incident.txt --file deploy.txt --file config.txt --out report.md
```

Answer `yes` for each file. Nothing is sent until all three are approved. Stderr shows the injected failure and model switch, then the proposal, review, and reconciliation. The Nebius config uses Qwen and GPT-OSS as different model families when both are available; the local config reports that its reviewer was not independent.

Stdout shows the final answer and which quotes were found. Exact matches verify that the quoted text exists, not that the conclusion is right. A verified quote can still support a wrong conclusion: in local rehearsals a small model missed the pool-size change and approved itself, and sometimes returned no evidence lines at all. The tool says which approved files have no verified quote. Model output can vary; a missing or altered quote yields exit 2. The Markdown report includes the reviewer verdict, source byte counts and hashes, and checks.

For a retake, delete `.demo-data` in `demo/` to reset routing history and the failed primary's 10-minute cooldown. Choose another report path or pass `--force` to replace `report.md`.
