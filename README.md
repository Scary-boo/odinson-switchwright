# Odinson Switchwright

Provider-independent model routing and collaborating specialist agents. Python standard library only; no network calls unless you configure a provider.

**Status: v0.4.0 (unreleased), early MVP / alpha. The API and config format may change.** 264 automated tests (mock provider; the real file-symlink test is skipped where Windows refuses to create symlinks) cover routing, recovery, collaboration guard rails, cancellation, approvals and security regressions. Mock tests prove logic, not model quality. Developed on Windows 11; `requires-python` is `>=3.10`. CI runs Linux and Windows on Python 3.10-3.14; macOS is untested.

Live evidence (real models, not mock) is in [`docs/verified-runs`](docs/verified-runs): a cross-family collaboration run, a 5-task benchmark and a live failover/cooldown run. They show the machinery works end to end; they do **not** show that one model is better than another.

## What it does
- **Routing:** each task (kind, complexity, importance, context size) is scored against every configured model on capability, speed, pace-aware usage headroom, observed reliability and resource cost. No vendor or model is preferred by default; lower usage is never treated as "better" by itself.
- **Recovery:** rate limits, auth errors and outages put the provider on a cooldown and fall back to the next candidate; transient errors retry once; a failed quality check *escalates* to a stronger model and never re-runs the one that failed.
- **Collaboration:** propose, then independent review (a different model family when one exists), revise, then coordinator reconciliation. Help requests are bounded, deduplicated and cannot be circular. File claims stop two agents writing the same path.
- **Safety:** an approval gate (deny by default) is enforced for metered spend; other action classes (publish, destructive, system) are defined in the gate for callers to use but are not yet enforced elsewhere in the library; a resource guard keeps local models off while a game or other heavy process runs; command providers never use a shell and start hidden on Windows; cooperative cancellation kills child processes.
- **Usage honesty:** token counts a provider does not report are stored and shown as unknown (`null`), never as zero.
- **Records:** every route, call, error, cooldown, help request, review and approval is a JSON line in `.odinson-switchwright/events.jsonl`; usage and context live in SQLite. These files are written to a `.odinson-switchwright/` directory under the directory you run the command from (it is created on first use and is git-ignored in this repo). Set `"data_dir"` in your config to put it somewhere else.

## Review: check what a model says about your files
Made for questions like "what broke?" over a few logs and configs. You approve each file, one model answers, another reviews, and plain code then looks up every quoted line in the file it names. A rejected quote triggers one retry; anything still unfound is marked in red in the HTML report. A found quote shows the text exists, not that the conclusion is right. Try the [incident demo](demo/README.md).

## Vision and goals
Rather than relying on a single AI model for every task, Odinson Switchwright aims to coordinate multiple models and specialised agents by task complexity, cost, available resources and user preference, so individuals can configure an affordable, extensible personal AI ecosystem around their own needs.

- Make personal AI orchestration accessible and affordable.
- Reduce dependence on any single AI provider.
- Provide transparent execution and resource monitoring.
- Keep meaningful human control over automated actions.
- Support community contributions.

What exists today is the list under "What it does" above. Everything else (desktop interface, reusable agent templates, community channels) is planned, not shipped: see [ROADMAP](ROADMAP).

## Features at a glance
| Feature | Command | Status |
|---|---|---|
| Inspect a routing decision | `route` | 0.2.1 |
| One-off task, or multi-agent collaboration | `run`, `collab` | 0.2.1 |
| Conversation (history ends with the session) | `chat` | 0.2.1 |
| Usage report | `report` | 0.2.1 |
| Check configured models are reachable and listed (no tokens) | `check` | 0.3.0 |
| Notes you choose to keep | `memory`, `/remember` | 0.3.0 |
| Approved preview of one local text file | `read-text` | 0.3.0 |
| Let the model ask to read one of those files | `chat --allow-read-text` | 0.3.0; off by default, you approve each read |
| Review approved files and verify quoted evidence | `review` | 0.3.0 |

## Install and try
No API key needed. From a checkout of this repository, in an activated virtual environment (Python 3.10+):

```
python -m pip install .
odinson-switchwright init
odinson-switchwright chat
```
`init` writes a config for a built-in mock model that only echoes your text, so this shows the program works, not what a model would answer. Type `/exit` to leave.

## Quick start from GitHub
Needs Python 3.10+ and Git. This installs the published `main` branch, which may not include unreleased features.

```
python -m venv .venv
.venv\Scripts\activate          # Windows PowerShell or cmd
source .venv/bin/activate       # Linux (use this line instead)
pip install git+https://github.com/Scary-boo/odinson-switchwright
odinson-switchwright init       # writes odinson-switchwright.json, never overwrites
odinson-switchwright route "design a migration plan" --importance 0.8
odinson-switchwright chat
```
To talk to a real model, edit `providers` and `models` in `odinson-switchwright.json`; `examples/` shows the format. Run commands from the same folder so they find the config and data. For development: `pip install -e .[dev]` and `pytest`.

## Preview a workspace text file

From a trusted **local** working directory, create `workspace-text/` and put a non-sensitive UTF-8 file named `note.txt` inside it. In an interactive terminal, run:

```text
odinson-switchwright read-text note.txt
```

Type `yes` to approve that one read. A blank answer, `no`, or redirected terminal streams deny it. The command accepts only simple `.txt` filenames directly inside `workspace-text/` (no paths or links), up to 4,096 bytes. It prints an escaped JSON string to the terminal; it does not load config, write files, run commands, or send any data to a model. To discuss the text, review it and deliberately paste what you want to share into `chat`; that sends the pasted text to your configured provider. `run` and `collab` cannot use the reader. Use it only in a workspace you control, not a shared or network-mounted directory.

### Letting the model ask (off by default)
```text
odinson-switchwright chat --allow-read-text
you> read note.txt
```
The model can ask for a file; you see which one and answer `yes` or `no` each time. A `yes` **sends the file's content to your model provider** (possibly a different one if a fallback happens). The same filename, size and link limits apply, redirected input is always refused, and one message can trigger at most 3 requests. The content is not kept in chat history, but the model's reply, which may quote it, is. A file can contain text that tries to steer the model, so read replies critically.

The request is a plain-text JSON reply, not a provider's native tool API, so a model that adds other words around it will not trigger a read. The built-in mock model asks when you type `read <name>.txt`. It has had one short manual check with a real local model (`qwen2.5-coder:7b` through Ollama, `examples/ollama.json`), which is not a reliability measurement; no cloud model has been tried.

## Evidence review
```text
odinson-switchwright review "What caused the incident?" --file incident.txt --file config.txt --out report.html
```
Each file in `workspace-text/` needs its own `yes`, and its content then goes to your model provider(s). One model proposes, a second reviews (a different family when one is available) and a coordinator reconciles. If an independent reviewer approves and every quote already checks out, that last call is skipped. Plain code then checks that every quoted line really exists in the approved file. That proves the quote exists, **not** that the conclusion is right. The HTML report highlights each quote in its source. A walk-through with synthetic data is in [demo/](demo/README.md).

## Failover example
`examples/nebius-failover.json` lists a primary provider that is deliberately unreachable (an **injected** failure, port 9 on your own machine) and [Nebius Token Factory](https://docs.tokenfactory.nebius.com/) second.
```text
export NEBIUS_API_KEY=...          # PowerShell: $env:NEBIUS_API_KEY="..."
odinson-switchwright --config examples/nebius-failover.json run "say hello"
```
The `attempts` list shows `primary-down: unavailable` and then the Nebius result. This calls a paid service, although Nebius may give free credits; check its current pricing. The path is tested against a local fake server only, **not yet against Nebius**.

## Memory
```
odinson-switchwright memory add "I prefer short answers"
odinson-switchwright memory              # numbered list and the file's location
odinson-switchwright memory forget 1
```
Inside `chat`: `/remember <note>`, `/memory`, `/forget <number>`.

- Nothing is saved unless you ask. Chat history itself is still discarded on exit.
- Notes are plain, unencrypted text in `memory.txt` in the data directory. You can edit it by hand, one note per line. Do not store passwords or keys.
- `chat` sends your notes with every message to whichever model provider answers. `run` and `collab` do not use them.
- Limits: 50 notes of 500 characters.

Providers: `openai_compat`, `anthropic`, `ollama`, `command` (wrap any CLI), `mock`. All of them report an empty answer as a failure, so the next model is tried, and flag an answer cut off at the output limit. API keys are read from environment variables named in the config, never stored.

## Benchmark
`python benchmarks/run_benchmark.py --config my.json --out results.json` runs fixed tasks on every configured model with automatic checks (exact text, regex, JSON keys, or Python unit tests run in an isolated interpreter) and reports pass, latency, tokens (or unknown) and the configured local-resource weight.

## Limits (honest list)
- The bundled benchmark tasks are easy; the two models tried passed all of them, so they do not rank models yet.
- The command provider cannot read token counts (reported as unknown) and its served-model name is the one requested.
- macOS is untested. It is a library and CLI, not a full assistant: see [how it compares](docs/COMPARISON.md).
- Model strength numbers in the config are your estimates; automatic calibration from outcomes is not built yet.
- Usage allowances are supplied by you (or a script); there is no automatic provider usage scraping.
- No streaming, web UI, voice, scheduler or messaging channels. The only tool is the opt-in file read; no native provider tool APIs.
- The `read-text` command is a local preview that sends nothing. Only `chat --allow-read-text` can send file content to a model, after your `yes`.
- `chat` history is not saved. Memory holds only notes you add, as unencrypted text.

Renamed from PersonalAI in 0.2.0: import `odinson_switchwright`, and the data directory is now `.odinson-switchwright/` (move an old `.personalai/` there to keep its records).

Independent project, not affiliated with or endorsed by Marvel or Disney.

MIT licensed. See NOTICE.md.
