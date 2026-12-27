# Changelog

## Unreleased
- Verified the test suite on Python 3.11 and 3.12 (Windows) in addition to 3.14; third-party licence statements in NOTICE re-checked.

## 0.1.0 (initial release)
- Router, executor (fallback, cooldown, escalation, cancellation), collaboration (propose / independent review / revise / reconcile, bounded help, file claims), usage store, approval gate, providers (openai_compat, anthropic, ollama, command, mock), CLI.
- Unknown token counts are `None`/`null`, not zero.
- Reproducible benchmark harness and verified-run records.
- Security review fixes: sanitised cooldowns, strict approvals, https + no redirects, atomic claims, fenced untrusted text.
