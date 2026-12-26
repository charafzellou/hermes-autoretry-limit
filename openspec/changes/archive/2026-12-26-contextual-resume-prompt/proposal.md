# Proposal

## Why

A resumed session receives only "Continue where we left off." The model is not told that it was cut off, that time has passed or that its last step may be unfinished, so it can repeat work, trust stale state or invent work when the task was already done.

## What Changes

- The resume message says why and when the session stopped, and when it was resumed.
- It says that the last request still stands, because Hermes's own notice for a failed turn asks the user to send it again.
- It asks the model to check the current state before continuing, not to repeat finished work, and to stop if the task was already complete.
- Times that are not known are left out.

Out of scope: a configurable or translated message, and any summary of the earlier conversation, which Hermes already restores.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `scheduled-resume`: the content of the message that continues the session.

## Impact

- Code: `__init__.py` and `tests/test_hooks.py`.
- Docs: `docs/how-it-works.md` and `docs/faq-and-troubleshooting.md`, where they quote the old message.
- Each resume sends slightly more input tokens.
- Archive `make-recheck-chain-durable` first, because this builds on its code.
