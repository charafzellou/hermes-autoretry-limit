# Design

## Context

See proposal.md for the motivation. Relevant Hermes behaviour, read in `cron/jobs.py` and `cron/missed_runs.py` of the installed version:

- Hermes stores a recurring job's next run itself, whether or not the script succeeded.
- A one-shot missed by more than 120 seconds is dropped. A recurring job runs once on return by default (`cron.catch_up_missed`).
- `hermes cron remove` on a running job cancels that run, which would kill a session it had just resumed, and deletes its saved output.

A probe in a throwaway `HERMES_HOME` on macOS confirmed that a recurring `--no-agent` job kept firing after a run that exited 3. Calling `hermes cron edit <name> --repeat 1` from inside its own run let that run finish, marked the job `completed`, stopped later runs and kept the output.

## Goals / Non-Goals

**Goals:**
- No single failed command, crash, kill or missed run can end the checks.
- Keep the first check close to the provider's reset time.

**Non-Goals:**
- Running without a working Hermes scheduler. If the gateway is stopped, checks wait until it is back.
- Retrying a resume that was started and failed.

## Decisions

**One hourly cron expression.** The job uses `<minute> * * * *` with `--timezone UTC`, where the minute comes from the fire time rounded up. One job therefore covers both the first check and all later ones.
- *Retrying `cron create` a few times* was rejected: the chain still ends if every attempt fails, and it does not help with crashes.
- *`every 60m`* was rejected: it counts from creation, so the first check could be up to an hour late.
- *A one-shot plus a recurring backup* was rejected: two jobs per session to keep in step.

**A script per job.** Each script carries its own job name and passes it to `run_scheduled_resume`. A shared per-session script would be overwritten by the next halt, and the old job could then act as the new one.

**Retire with `cron edit --repeat 1`, before launching the resume.** The probe showed this is safe during a run. Doing it before the launch means a resume killed at the script limit still leaves a retired job. `resumed_at` in the marker continues to prevent a second resume if retiring fails.

**The marker is not rewritten on a closed check.** Its fire time stays in the past, so a new halt in that session can create a fresh job, as it can today. The older job then sees that it is no longer the owner and retires.

**Old jobs convert themselves.** Scripts from the previous version pass no job name. They are accepted as owners, and a closed check creates the hourly job. This one step still depends on `cron create`; if it fails, the old `hop_failed` message is printed.

**A second look for the marker.** The job exists a moment before its marker is written. If the hourly minute falls in that gap, the run waits 10 seconds and reads the marker again before retiring.

**No `--interpreter`.** The previous version passed the plugin's own `sys.executable`. On a managed macOS install that is a bare Python that cannot import Hermes, so under cron the check saw no configured routes or usage windows and kept waiting although a fallback was open. Hermes's default choice can import it.

## Risks / Trade-offs

- [Hourly runs before a distant reset, up to about 740 for a monthly allowance] → Each only loads the plugin and reads a file, with no usage or LLM call.
- [Retired hourly jobs are not covered by Hermes's clean-up of completed one-shots, so they stay in `hermes cron list --all`] → Document `hermes cron remove`. They are hidden from the normal list.
- [Generated scripts accumulate, one per job] → Same kind of leftover as today, a few kilobytes each. Document that they can be deleted once no job uses them.
- [A user sets `cron.catch_up_missed: false`] → A missed check is skipped, and the next hourly one still runs.
- [Hermes changes `cron edit --repeat`] → Retiring fails visibly in the job output and the job keeps ending as `obsolete`. No session is resumed twice.

## Migration Plan

Update the plugin and start a new Hermes session. Queued one-shot jobs keep working as described above. To roll back, restore the previous version and remove any hourly jobs with `hermes cron remove`, because the previous version does not accept the job name their scripts pass.

## Verification

Run on macOS on 26 December 2026 in throwaway `HERMES_HOME`s with a fake provider. The job's schedule was changed to every minute so that `hermes cron tick` could fire it repeatedly.

| Run of the same job | Result |
|---|---|
| Every route closed | `hop`, still scheduled |
| Check killed (SIGKILL) | Run recorded as failed, still scheduled |
| Check crashed (exception on load) | Error printed, still scheduled |
| Every route closed again | `hop`, still scheduled |
| Fallback route open | Job retired, session answered through the fallback, `resumed` |
| Next tick | No run |

`tests/e2e_failover.py` also ended with `E2E OK`. Not run: Windows, Linux, and a wait through a real provider reset.
