# How this compares with personal AI assistants

Checked 2026-12-27 from each project's own pages. Features change quickly; follow the links.

**Short version: Odinson Switchwright is not yet a personal assistant.** It is an alpha routing and multi-agent library with a command line. If you want an assistant to use today, use one of the four below.

| Capability | [ChatGPT](https://help.openai.com/en/articles/20001275-agentic-tools-in-chatgpt) | [Claude](https://support.claude.com/en/articles/13345190-get-started-with-claude-cowork) | [OpenClaw](https://github.com/openclaw/openclaw) | [Hermes Agent](https://github.com/NousResearch/hermes-agent) | This project |
|---|---|---|---|---|---|
| Chat interface | Web, desktop, mobile | Web, desktop, mobile | Messaging channels, apps, web UI, terminal | Terminal, desktop, mobile, messaging | Command line chat |
| Voice | Yes | Not checked | Not checked | Voice memo transcription | No |
| Memory across sessions | Yes | Yes | Yes | Yes | Notes you add yourself (unreleased); no automatic memory |
| Connectors / tools | Connected apps, browser | Connectors, code execution | Channels, plugins | Tools, skills, terminal backends | One opt-in, approved file read (unreleased) |
| Scheduled tasks | Not checked | Yes | Not checked | Yes | No |
| Choose model vendors | OpenAI models | Anthropic models | Swappable | Swappable | Swappable |
| Open source | No | No | MIT | MIT | MIT |

"Not checked" means exactly that, not that the feature is missing.

## What this project does that may be useful on its own

- A route decision you can inspect (`odinson-switchwright route "..."`) before anything runs.
- Token counts a provider does not report stay unknown rather than zero.
- Small, standard-library-only code with tests for fallback, cancellation and approval rules.

These are design properties, not a claim to do better than the products above; no head-to-head test has been run.

## Gaps, in the order they matter

1. Conversation is command-line only, without streaming or saved sessions (`chat`, 0.2.1).
2. Only one tool (approved file read, unreleased); no native tool APIs.
3. No memory that builds up from use; only notes you add (unreleased).
4. No scheduler or messaging channels.
5. Setup needed a hand-written config. Addressed in 0.2.0 by `init`.
