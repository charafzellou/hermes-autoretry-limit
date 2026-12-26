# Design

## Context

Jobs retire through `hermes cron edit --repeat 1`, which keeps them and their output. `hermes cron remove` deletes both, and stops a run that is still active. A probe showed that it exits 1 with "not found" for a job that does not exist.

## Goals / Non-Goals

**Goals:** nothing for the user to tidy up, and a week to look into a problem.

**Non-Goals:** cleaning up after Hermes itself.

## Decisions

**A record of retired jobs, not a search by name.** `state/retired_jobs.json` stores each job's name and retirement time. Only what the plugin itself retired can be removed, so a pattern can never match something else.

**7 days.** By then no run can still be active, and the output has been available for a week.

**Run it when another job retires.** That happens once per halt, in a cron job rather than in a Hermes turn. New leftovers appear at the same rate, so they stay limited.

**Script last.** If removing the job fails, the script it needs is still there.

## Risks / Trade-offs

- [The last leftovers stay if the plugin is never needed again] → A few kilobytes. Documented.
- [Output older than a week is lost] → Copy it before then. Documented.
- [Leftovers from version 0.4.0 stay] → The documentation keeps the manual steps for them.
