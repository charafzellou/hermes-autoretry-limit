# Design

## Context

`schedule_resume_job` returns nothing when `hermes cron create` fails, and the hook then stops. A probe showed that without a gateway, `cron create` succeeds with exit code 0 and prints "Scheduler is not ready for profile ...".

## Goals / Non-Goals

**Goals:** no halted session is forgotten because of one failed command, and a stopped scheduler does not go unnoticed.

**Non-Goals:** a background service of our own.

## Decisions

**A marker without a job means "still to be scheduled".** It carries an explicit `unscheduled` flag, so that it is not confused with markers of old one-shot jobs, which have no job name either.

**Retry on Hermes activity.** The hooks and plugin loading are the only moments the plugin runs without a job. A retry runs in a background thread, because `cron create` can take up to 30 seconds. The state lock and a "last tried" time ensure that one process does it.
- *Waiting and retrying inside the failing turn* was rejected: it would hold up Hermes.

**Recognise the scheduler warning by its text.** The alternative is Hermes's internal heartbeat functions. If the wording changes, only the warning is lost.

## Risks / Trade-offs

- [If Hermes is not used again, nothing is retried] → Stated in the documentation. Opening any session triggers a retry.
- [The scheduler note may be out of date once the gateway starts] → The status describes the moment of scheduling and points to the live check.
- [A process may end before its background retry finishes] → The marker still has no job, so a later one tries again. If the job was created but not recorded, it finds no matching marker and retires.
