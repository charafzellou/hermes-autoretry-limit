# Proposal

## Why

A session you have given up on still resumes and uses quota. The only way to prevent it is to find and delete a marker file by hand.

## What Changes

- `hermes autoretry cancel <session>` cancels one pending resume, and `hermes autoretry cancel --all` cancels all of them.
- A resume is dropped when the session has waited longer than a maximum, 31 days by default.
- The new setting `max_wait_hours` changes that maximum, and `0` removes it.
- The default is long enough for every known reset, including monthly ones, so it only affects sessions that are still waiting after that.

Out of scope: detecting that a session was abandoned, stopping a resume that is already running, and listing sessions, which `add-status-command` covers.

## Capabilities

### New Capabilities

- `resume-management`: commands to control pending resumes.

### Modified Capabilities

- `resume-scheduling`: waits longer than the maximum are not scheduled.
- `scheduled-resume`: resumes that have waited too long expire.

## Impact

- Code: a new `cli.py`, and `__init__.py` with their tests.
- Hermes: uses `register_cli_command`, and reads the plugin's own settings in `config.yaml`. This is the plugin's first setting.
- Docs: `README.md`, `docs/faq-and-troubleshooting.md`, `docs/how-it-works.md`, `docs/architecture.md` and `docs/limitations.md`.
