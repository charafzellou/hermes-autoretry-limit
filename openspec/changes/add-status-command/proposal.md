# Proposal

## Why

To see what the plugin is doing, you have to combine `hermes cron list`, marker files and halt records by hand.

## What Changes

- `hermes autoretry status` lists the sessions waiting to resume, with their next check and the attempts used.
- It also lists the providers the plugin counts as closed, and when each is expected to reopen.

Out of scope: live usage figures, which `hermes usage` already shows, a machine-readable format, and session titles.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `resume-management`: a read-only status command.

## Impact

- Code: `cli.py` and its tests.
- Docs: `README.md` and `docs/faq-and-troubleshooting.md`.
- Needs `cancel-and-expire-resumes`, which adds the `hermes autoretry` command.
