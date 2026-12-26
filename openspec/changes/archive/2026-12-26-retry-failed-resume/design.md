# Design

## Context

Today the run writes `resumed_at`, retires the job and then starts `hermes chat --resume`. Relevant behaviour, read in the installed Hermes:

- At the script time limit, Hermes kills the script and all its descendants, so the plugin gets no chance to clean up. A probe showed that the backend then interrupts the turn at once, so a killed attempt does not keep working in the background.
- The scheduler skips a job that is still running in the same gateway process.
- A one-shot turn exits with 0 only when it completed. Failed, partial, interrupted and empty turns exit non-zero.

The plugin's `post_api_request` hook also runs for the resumed turn, where the first successful call deletes the session's marker. Without a change there, a later kill would leave nothing to retry from.

## Goals / Non-Goals

**Goals:** survive a failed or killed resume, with a firm limit on attempts and no two attempts at once.

**Non-Goals:** telling permanent failures from temporary ones, or making long tasks fit into one hour.

## Decisions

**The marker counts attempts.** `attempts` and `attempt_started_at` are written before the launch. Once the process ends, `attempt_started_at` is cleared. A start time that is still set therefore means the attempt was killed or is still running. Markers with the old `resumed_at` stay `obsolete`.

**Recognise our own resume by its message.** The marker stores the exact message before the launch. The `pre_llm_call` hook reports each turn's message and turn ID. When the message matches, the turn ID is noted in the marker, and `post_api_request` keeps the marker for calls from that turn.
- *An environment variable set at launch* was the original plan and does not work. Hermes runs turns in a long-lived backend that keeps the environment of whatever started it. With a backend already running, a probe showed the resumed turn did not see the variable. An earlier probe had passed only because it started the backend itself.
- *A separate attempts file* was rejected: the plugin could then no longer tell whether the user had continued the session.

If the message is ever not recognised, the first successful call deletes the marker as before: a later failure is then not retried, but nothing runs twice.

**After the process ends, read the marker again:**

| Marker | Exit code | Result |
|---|---|---|
| Gone | Any | The user continued: retire |
| Names another job | Any | New halt, new job: retire |
| Still ours | 0 | Delete the marker, retire: `resumed` |
| Still ours | Not 0, attempts left | Keep the job: `resume_failed` |
| Still ours | Not 0, third attempt | Retire, print the manual command: `resume_failed` |

**Three attempts, as a constant.** Every non-zero exit counts the same, because the exit code does not reliably say whether the cause is permanent. Attempts are about an hour apart, or two after a kill at the time limit.

**55 minutes for `busy`.** This covers a gateway restart that leaves the old run alive. It is just under the hourly interval, so a normal retry is not delayed.

## Risks / Trade-offs

- [A task that needs more than three hours is killed three times and then stops] → Each attempt keeps the progress already saved in the session. Document `cron.script_timeout_seconds` for longer tasks.
- [A repeated attempt redoes a step with side effects] → The message tells the model to check the current state first. This cannot be ruled out.
- [With a script time limit above one hour, an attempt that outlives its gateway could overlap a new one after 55 minutes] → Needs both a longer limit and a gateway crash. Documented, not handled.
- [Rolling back while a retry is pending] → The previous version ignores the count and resumes once more.

## Verification

Run on macOS on 26 December 2026 with `hermes cron tick`, throwaway `HERMES_HOME`s and a fake provider. The job ran every minute and `cron.script_timeout_seconds` was 25. Before the second attempt of the first scenario, its start time was moved back to skip the 55-minute wait.

| Scenario | Run | Result |
|---|---|---|
| Killed | Attempt 1: one successful call and a tool run, then killed at the time limit | Marker kept with `attempts: 1`, job still scheduled |
| Killed | Next run | `busy`, no request sent |
| Killed | Attempt 2 | Message says the previous attempt was cut off; `resumed`, marker deleted, job retired |
| Killed | Next tick | No run |
| Failing | Attempts 1 and 2: provider answers HTTP 400 | `resume_failed`, job still scheduled |
| Failing | Attempt 3 | `resume_failed`, manual command printed, job retired |
| Failing | Next tick | No run |

Not run: Windows, Linux, real providers, and a gateway crash during an attempt.
