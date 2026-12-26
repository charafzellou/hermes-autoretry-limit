# Proposal

## Why

The tests only run by hand, on whichever computer is in use. Linux has never been tested, version 0.4.0 has not been run on Windows, and three helper scripts only start on Windows. The next seven changes need a safety net first.

## What Changes

- GitHub runs the unit tests on Windows, macOS and Linux for every push to `main` and every pull request.
- Each system is tested with Python 3.11 and 3.14, the oldest and newest versions Hermes supports.
- The three helper scripts find Hermes on any system.
- The installation guide no longer states a fixed number of passing tests, which was already out of date.

Out of scope: running the end-to-end test on GitHub, which would need a full Hermes install, and any change to the plugin's behaviour.

This is the first of eight changes. Later ones may be adjusted as earlier ones are implemented:

| Order | Change | What it adds |
|---|---|---|
| 1 | `add-ci-test-matrix` | Automatic tests on three systems |
| 2 | `make-state-files-safe` | Safe updates when several sessions write at once |
| 3 | `cancel-and-expire-resumes` | A cancel command and a maximum wait |
| 4 | `add-status-command` | A view of waiting sessions and closed providers |
| 5 | `recover-failed-scheduling` | Retry when the first job cannot be created |
| 6 | `notify-resume-events` | Messages when a session waits, resumes or stops |
| 7 | `stagger-resumes` | Space between sessions that resume together |
| 8 | `clean-up-retired-jobs` | Removal of old jobs and scripts |

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None. Only tests, tooling and documentation change.

## Impact

- New: `.github/workflows/tests.yml` and a small shared helper in `tests/`.
- Changed: `tests/hermes_integration_check.py`, `tests/probe_usage.py`, `tests/dryrun_schedule.py`, `README.md`, `docs/installation.md`, `docs/faq-and-troubleshooting.md` and `docs/limitations.md`.
