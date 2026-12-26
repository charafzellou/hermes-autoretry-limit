# Proposal

## Why

Every halt leaves a retired cron job, its saved output and a script behind. They pile up until you remove them by hand.

## What Changes

- The plugin removes its own retired jobs, with their output and script, 7 days after they retired.
- It never touches a job that is still in use, or anything it did not create.

Out of scope: leftovers from before this version, which cannot be told apart safely, and a setting for the 7 days.

## Capabilities

### New Capabilities

- `job-cleanup`: when and how the plugin removes its own leftovers.

### Modified Capabilities

None.

## Impact

- Code: `schedule.py`, `state.py`, `__init__.py` and their tests.
- Hermes: also uses `hermes cron remove`.
- Files: a list of retired jobs in `state/.retired`.
- Docs: `docs/faq-and-troubleshooting.md` and `docs/architecture.md`.
- Needs `make-state-files-safe`.
