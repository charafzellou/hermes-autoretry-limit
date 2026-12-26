# Design

## Context

A job runs at one fixed minute of every hour, so two jobs with the same minute meet again at every check. Hermes runs due jobs in parallel. The plugin already checks usage before each resume.

## Goals / Non-Goals

**Goals:** a head start for each session, without coordination while jobs run.

**Non-Goals:** strictly one session at a time.

## Decisions

**Spread at scheduling time.** The minute is chosen once and also spaces the later hourly checks.
- *One at a time with a lock* was rejected: a resumed turn can take an hour, so the fifth session could wait five hours while quota is available.

**5 minutes.** This is enough for the earlier session's first calls to show whether the window is really open, and leaves 12 slots an hour.

**First come, first served.** The order of halting is already known. Resuming the most recent session first would mean moving jobs that already exist.

**Reserve the minute under the state lock.** Creating a job takes seconds, so the chosen minute is noted before `cron create` runs. A reservation without a marker lapses after 2 minutes. The time is read after the lock is taken: with the time from before the wait, a parallel test showed two processes getting the same minute.

**Compare minutes of the hour, not full times.** Two sessions with resets hours apart can still meet later if both keep checking.

## Risks / Trade-offs

- [A session may start up to 55 minutes later than it could] → Only with many sessions waiting. With two, it is 5 minutes.
- [Two long sessions can still overlap and share the window] → Accepted. The later one waits again if the window closes.

## Verification

Eight parallel processes got eight different slots in six repeated runs on Python 3.11 and 3.14. In `tests/e2e_failover.py`, two sessions halted by the same limit in a real Hermes got jobs at minutes 1 and 6.
