# Proposal

## Why

When a resume fires while every provider is still closed, the plugin creates a new cron job for the next check. If that one creation fails, or the check crashes, is killed or is missed while the computer sleeps, nothing is queued any more and the session stays stopped until the user notices.

## What Changes

- Each waiting session gets one recurring hourly cron job instead of a chain of one-shot jobs. A check that finds everything closed no longer has to create anything for the next one to happen.
- The first useful check still happens when a provider is expected to reopen. Hourly runs before that do nothing.
- Checks repeat every 60 minutes instead of about 56.
- A job retires itself once its session has been resumed, has progressed or has a newer job. Retiring keeps its saved output.
- Scheduled checks use Hermes's default Python instead of the plugin's own, which on some installs could not read the fallback chain or usage windows.
- The `hop_failed` outcome disappears for new jobs. One-shot jobs queued by the previous version still work and switch to an hourly job at their next check.

Out of scope, each a possible later change (provisional):

| Order | Change | What it adds |
|---|---|---|
| 1 | `retry-failed-resume` | Try again when the resumed Hermes process itself fails or is killed at the one-hour script limit |
| 2 | `retry-first-schedule` | Recover when the very first job cannot be created |
| 3 | `clear-halt-on-success` | Forget a provider's halt record once a call to it succeeds |

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `resume-scheduling`: the queued job becomes recurring, and the marker identifies which job owns the session.
- `scheduled-resume`: checks continue without rescheduling, and finished jobs retire themselves.

## Impact

- Code: `schedule.py`, `__init__.py` and their tests, plus `tests/e2e_failover.py`.
- Docs: `README.md`, `plugin.yaml`, and the pages in `docs/` that describe the 55-minute chain.
- Hermes: also uses `hermes cron edit`, and `--timezone` on `hermes cron create`. No new dependency.
- `hermes cron list` shows one hourly job per waiting session. Retired jobs appear only with `--all`.
