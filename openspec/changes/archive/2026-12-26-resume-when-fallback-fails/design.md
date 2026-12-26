# Design

## Context

A probe in a real Hermes showed what a plugin sees after a halt with a fallback that is not set up, and with one that answers 401. In both cases Hermes ends the turn with the `on_session_end` hook, `failed` true, `interrupted` false and the same `turn_id` as the halt. When a fallback answers, `post_api_request` fires first and the turn ends as completed.

## Goals / Non-Goals

**Goals:** no usage-limit halt ends without either an answer or a scheduled resume, whatever the reason the fallback failed.

**Non-Goals:** predicting whether a fallback works.

## Decisions

**React to the end of the turn.** At a halt that is left to Hermes, the plugin remembers it in memory, because the turn ends in the same process. A successful call forgets it. A failed end of the same turn schedules the resume.
- *Asking Hermes whether a provider is set up* was rejected: it relies on internal functions and misses revoked logins, exhausted credentials and rejected models.
- *Always scheduling a resume and cancelling it on success* was rejected: every working failover would create a cron job and announce a wait.

**Ignore failed fallbacks for this wait only.** They are stored in the marker as `skip_routes`. Otherwise the job would see them as open and use up its three attempts before the halted provider reopens.

**Fallbacks passed over earlier in the same turn count as failed too.** If Hermes has moved on to a later route, the earlier ones did not take over.

**A route with a known reopening time is never ignored.** It hit a limit; it did not fail.

## Risks / Trade-offs

- [A fallback with a brief outage is ignored until the halted provider reopens] → The notification names it, and continuing the session by hand works at any time.
- [A fallback repaired while a session waits is not picked up] → Same. The next halt considers it again.
- [Hermes crashes before the turn ends] → Nothing is scheduled, as today.

## Verification

In `tests/e2e_failover.py`, with a real Hermes on macOS, a fallback that is not set up and one that answers 401 both led to a resume for the halted provider. The job then ended as `hop` instead of using an attempt on the broken fallback.
