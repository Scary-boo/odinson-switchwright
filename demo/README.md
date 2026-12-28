# Demo: keep working when a model goes down, and approve what it reads

A synthetic incident note, a primary model that is **deliberately unreachable** (an injected failure:
port 9 on your own machine), and a second model that takes over.

## Setup
Python 3.10+. From the repository root, in an activated virtual environment:
```text
python -m pip install .
cd demo
```
Nebius run (needs a [Token Factory](https://docs.tokenfactory.nebius.com/) key; check pricing first):
```text
export NEBIUS_API_KEY=...          # PowerShell: $env:NEBIUS_API_KEY="..."
odinson-switchwright --config nebius.json chat --allow-read-text
```
Rehearsal without any account (needs [Ollama](https://ollama.com) and `ollama pull qwen2.5-coder:7b`):
```text
odinson-switchwright --config rehearsal.json chat --allow-read-text
```

## Script
1. `Read incident.txt, then give the likely cause and three follow-up actions.`
2. A `switch:` line shows the primary failing and which model took over.
3. The model asks to read the file. Answer `yes`. The content is then sent to that model.
4. `/exit`, then `odinson-switchwright --config nebius.json report` for the recorded calls
   (use `rehearsal.json` for a rehearsal).

Keep it to one request: file content is not kept in chat history, so a follow-up question cannot see it.
A failed provider is skipped for 10 minutes, so before another take delete the `.demo-data` folder,
or no `switch:` line appears.

Model replies vary and can be wrong. The Nebius path has been tested against a local fake server, not yet against Nebius.
