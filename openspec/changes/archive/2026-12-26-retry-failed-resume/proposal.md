# Proposal

## Why

The plugin marks a session as resumed and retires its job before it knows how the resume went. If the resumed process fails, or Hermes kills it at the cron script time limit (one hour by default), the session stays stopped until the user notices.

## What Changes

- A job retires only after its resume succeeds, is no longer needed or has been tried 3 times.
- A failed or killed resume is tried again by the same hourly job if a provider is usable.
- After the third failed attempt the job stops and prints the manual resume command. A new usage-limit halt starts a new count.
- If you continue the session yourself, there are no more attempts.
- A repeated attempt tells the model that the previous one was cut off.

Out of scope: raising Hermes's one-hour limit, continuing a killed run where it stopped, notifications, and retrying when the very first job cannot be created.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `scheduled-resume`: attempts, when a job retires and what happens after a failure.
- `resume-scheduling`: a resumed session's own calls no longer cancel its retry.

## Impact

- Code: `__init__.py` and `tests/test_hooks.py`, with one more Hermes hook, `pre_llm_call`, also listed in `plugin.yaml`. `tests/e2e_failover.py` now stops the backends it starts. No change to generated scripts.
- Docs: `README.md`, `docs/how-it-works.md`, `docs/architecture.md`, `docs/limitations.md`, `docs/installation.md` and `docs/faq-and-troubleshooting.md`.
- Quota: a failing session can use up to three resume attempts instead of one.
- Archive `make-recheck-chain-durable` and `contextual-resume-prompt` first. This change builds on both.
