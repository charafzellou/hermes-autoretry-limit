# Design

## Context

`schedule_resume_job` returns nothing when `hermes cron create` fails, and the hook then stops. A probe showed that without a gateway, `cron create` succeeds with exit code 0 and prints "Scheduler is not ready for profile ...".

## Goals / Non-Goals

**Goals:** no halted session is forgotten because of one failed command, and a stopped scheduler does not go unnoticed.

**Non-Goals:** a background service of our own.

## Decisions

**A marker without a job means "still to be scheduled".** It carries an explicit `unscheduled` flag, so that it is not confused with markers of old one-shot jobs, which have no job name either.

**Keep trying in the background of Hermes.** Turns run in a long-lived Hermes backend, which stays after a failed turn. One background thread there looks once a minute for sessions that are due. Provider calls in any session start the same thread if the first process is gone. The state lock and a "last tried" time ensure that one process does each try.
- *Trying only on Hermes activity* was the original plan. The end-to-end test showed that nothing then happens while the user is away, which is when it matters.
- *Trying when Hermes loads the plugin* was dropped: short commands, including `hermes cron create` itself, load it too and would end before a try has finished.
- *Waiting and retrying inside the failing turn* was rejected: it would hold up Hermes.

**No immediate repeat after a timeout.** The command may have created the job anyway, so a repeat could create two. The script is kept in that case, so that such a job can retire properly.

**Recognise the scheduler warning by its text.** The alternative is Hermes's internal heartbeat functions. If the wording changes, only the warning is lost.

## Risks / Trade-offs

- [If no Hermes process runs, nothing is retried] → Stated in the documentation. The next call in any session starts the tries again.
- [The scheduler note may be out of date once the gateway starts] → The status describes the moment of scheduling and points to the live check.
- [A process may end before its background retry finishes] → The marker still has no job, so a later one tries again. If the job was created but not recorded, it finds no matching marker and retires.

## Verification

`tests/e2e_failover.py` blocks Hermes's job store for one halt in a real Hermes on macOS. Once unblocked, the job was created both without any further call and, with the backend stopped, after a call in another session. No scripts of failed tries were left. In the test homes no scheduler runs, and the status showed this correctly. Not run: Windows and Linux, which the GitHub tests cover for the unit tests only.
