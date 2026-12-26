# Proposal

## Why

When a provider recovers before its recorded reopening time, for example because Hermes switched to another credential, the plugin still counts it as closed. It can then schedule a resume although that provider is usable, or make a waiting session wait longer than needed.

## What Changes

- A successful call to a provider removes that provider's halt record, for all sessions.
- A different call that began before the halt was recorded does not remove it.
- This includes Copilot: a successful call lifts its monthly bench.

Out of scope: moving the first check of resumes that are already scheduled, and tracking halts per credential or per model.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `provider-failover`: when a halt record ends.
- `monthly-allowance-bench`: a successful call lifts the bench.

## Impact

- Code: `state.py`, `__init__.py` and their tests.
- State: entries in `state/provider_halts.json` also hold when they were recorded and by which request. Existing entries still work.
- Docs: `docs/limitations.md` ("Halt records outlive a recovery"), `docs/architecture.md`, `docs/how-it-works.md` and `README.md`.
- Independent of the other open changes.
