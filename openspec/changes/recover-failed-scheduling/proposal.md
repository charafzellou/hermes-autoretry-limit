# Proposal

## Why

If the first resume job cannot be created, the failure is only logged and the session is never resumed. If no Hermes scheduler is running, the job is created but never fires, and the plugin hides the warning Hermes prints about it.

## What Changes

- When creating the job fails, the plugin tries once more at once, and remembers the session if that fails too.
- It then tries again whenever Hermes next uses the plugin, in any session, at most every 5 minutes.
- When Hermes reports that no scheduler is running, the plugin logs a warning and notes it in the marker.
- `hermes autoretry status` shows both situations.

Out of scope: starting the gateway for the user, and recovering while Hermes is not used at all.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `resume-scheduling`: recovery after a failed job creation, and the scheduler warning.
- `resume-management`: both situations in the status.

## Impact

- Code: `schedule.py`, `__init__.py`, `cli.py` and their tests.
- Docs: `docs/limitations.md`, `docs/how-it-works.md` and `docs/faq-and-troubleshooting.md`.
- Needs `make-state-files-safe` and `add-status-command`.
