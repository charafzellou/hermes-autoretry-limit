# Proposal

## Why

Sessions stopped by the same limit all resume in the same minute. Together they can trip a short rate limit or use up the new window before any of them has finished.

## What Changes

- Resume jobs are spread out: each new job gets a minute of the hour at least 5 minutes from those of the other waiting sessions.
- The session that halted first resumes first. A later one starts up to 55 minutes after the reset.
- If an earlier session uses up the window again, the later ones see that it is closed and keep waiting, without using an attempt.

Out of scope: waiting for one session to finish before the next starts, choosing priorities, and moving jobs that are already scheduled.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `resume-scheduling`: how the job's minute is chosen.

## Impact

- Code: `schedule.py`, `state.py`, `__init__.py` and their tests.
- Docs: `docs/limitations.md` and `docs/how-it-works.md`.
- Needs `make-state-files-safe`, so that two sessions cannot take the same slot.
