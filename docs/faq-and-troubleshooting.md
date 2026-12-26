# FAQ & Troubleshooting

## "I hit a usage limit but nothing got scheduled"

Check, in order:

1. **Is the plugin actually enabled?**

   ```bash
   hermes plugins list --plain --no-bundled | grep hermes-autoretry-limit
   ```

   Should say `enabled`. If it says `not enabled`, run
   `hermes plugins enable hermes-autoretry-limit` and start a **new**
   session — plugins only load at session start, so an already-running
   session won't pick up a just-enabled plugin.

2. **Did the transform hook decline the failure?**

   The plugin only acts when `limits.classify_halt()` accepts the failure:
   a supported provider (anthropic / openai-codex / zai / copilot) and either
   usage-limit error text, or HTTP 429 with an exhausted usage window
   (>= 99 %). Copilot always needs the error text. A short per-minute
   throttle or a healthy-window 429 is deliberately left to Hermes's normal
   retry. Declines are not logged, so an absence of plugin log lines after a
   failure usually means it was declined.

3. **Was the turn recovered by something else?**

   The fail-fast verdict still lets Hermes rotate credentials / fall back
   to other providers first. If a fallback provider succeeded, the turn
   continued and there's nothing to schedule — working as intended.

   If the log says `Hermes's fallback chain switches to it` but the session
   stopped anyway, look for `Fallback to <provider> failed` right after it. That
   fallback isn't set up in Hermes: see "A fallback that isn't set up counts as
   usable" in [`limitations.md`](limitations.md).

4. **Is the reset too far away?**

   A reset beyond `max_wait_hours` (31 days unless changed) is not waited for. The
   log and a notification say so.

5. **Check the logs directly.** The plugin logs under the logger name
   `plugin.claude_usage_autoresume`. Depending on your Hermes logging
   config, look in Hermes's log output for lines starting with
   `hermes-autoretry-limit:`.

## "It scheduled a job but it never fired"

This is almost always the cron scheduler not running:

```bash
hermes cron status
```

If it reports the gateway/scheduler isn't running, install/start it:

```bash
hermes gateway install
# or, to test immediately without installing as a service:
hermes gateway run
```

`hermes cron create` will happily queue a job even with no scheduler
running — the job just sits there until something ticks it. This is
expected Hermes cron behavior, not a bug in this plugin. The plugin logs a
warning when it happens, and `hermes autoretry status` shows it as a "Problem". That note
describes the moment of scheduling and stays after you start the gateway.

If the status says "not scheduled yet" instead, the job could not be created. The
reason is in the log, and the plugin tries again every 5 minutes.

## "How do I check what's currently scheduled?"

```bash
hermes cron list
```

Look for a job named `hermes-autoretry-limit-<session-id>-<fire-epoch>-<random>`.
It runs every hour; runs before the reset do nothing. `hermes autoretry status`
shows the first run that may resume the session as its next check.

A job retires itself once the session has resumed or moved on. Retired jobs are
hidden from `hermes cron list` but stay in `hermes cron list --all` with their
output for a week. After that, the plugin removes the job, its output and its
script the next time another of its jobs finishes. Copy any output you want to
keep longer.

Leftovers from version 0.4.1 or older are not removed, because the plugin has no
record of them. Remove those jobs with `hermes cron remove <job_id>`, and their
scripts (`$HERMES_HOME/scripts/autoresume_*.py`) once no active job uses them.

## "What is it waiting for?"

```bash
hermes autoretry status
```

```
Sessions waiting to resume: 1

  local-449ae921b18c2f01b3fbad36b22777f0f300fff0c0f094dda32f9793cb5c3ec2
    State:       checking every hour for an open provider
    Halted:      2026-12-26 20:01 (zai)
    Next check:  2026-12-26 21:00
    Attempts:    0 of 3

Providers counted as closed:
  zai            until 2026-12-26 20:31
```

Times are local. The command only reads the plugin's own files, so it doesn't
notice a cron job you removed by hand, or a stopped scheduler: check those with
`hermes cron list` and `hermes cron status`. For live usage figures, use
`hermes usage`.

## "I don't see any notifications"

- **macOS** lists them under *Script Editor*, because they are sent with
  `osascript`. Allow them in System Settings → Notifications.
- **Windows** lists them under *Windows PowerShell*. Check that notifications are on
  and Do Not Disturb is off.
- **Linux** needs `notify-send` (often in a package called `libnotify-bin` or
  `libnotify`) and a desktop session.
- A gateway that runs as a system service may have no access to your desktop. Then
  use a messaging platform: see `notify` under "Settings" in
  [`limitations.md`](limitations.md).

A failed notification is logged as `notification to <target> failed`, with the
reason. For messages sent by a resume job, look in that job's saved output.

## "How do I cancel a scheduled resume?"

```bash
hermes autoretry cancel <session id>   # the beginning of the ID is enough
hermes autoretry cancel --all          # every waiting session
```

The session's cron job then retires at its next hourly run without resuming
anything. A resume that is already running is not interrupted, but it won't be
tried again. If the session hits a limit again later, a new resume is scheduled.

Don't use `hermes cron remove` for this. If the job is running a resumed session,
Hermes stops that session too, and the plugin would still consider a resume
pending.

To limit how long any session may wait, set `max_wait_hours` (see "Settings" in
[`limitations.md`](limitations.md)).

## "Will this resume EVERY halted session, or just the one I was in?"

Every session that halted with no usable fallback provider gets its own
independent scheduled resume, keyed by `session_id`. If you have several sessions
halted by the same account-wide usage cap (any supported provider), each
gets its own cron job and resumes its own conversation. The jobs start at least
5 minutes apart, in the order in which the sessions halted: see "Several sessions
stopped by the same limit" in [`limitations.md`](limitations.md).

## "Does this cost extra tokens or API calls?"

- The usage-window lookup (`limits.fetch_windows_cached`) calls the
  provider's usage endpoint (Anthropic OAuth usage API, Codex backend usage
  API, or Z.AI `/api/monitor/usage/quota/limit`) — account metadata calls,
  not model inference calls, cached for 60 s. No extra token spend.
- The cron job itself runs `--no-agent` (see
  [`how-it-works.md`](how-it-works.md#4-scheduling-the-resume-hermess-own-cron-system-checking-every-hour))
  — the scheduled job's own execution doesn't call the LLM. While every
  provider is closed, each hourly check costs at most one quota-API call per
  provider, not an LLM call.
- The resume it triggers (`hermes chat --resume <id>`) sends one new turn
  explaining the interruption (see
  [`how-it-works.md`](how-it-works.md#6-what-happens-when-a-provider-reopens))
  — this is a normal Hermes turn and will use tokens/usage exactly like any
  message you'd type yourself.

## "Does it work with API keys instead of OAuth?"

For Anthropic and OpenAI Codex: no — those need the subscription OAuth
login, because the usage-window APIs are subscription features (an API-key
billing wall has no periodic window to wait for; auto-resuming it would
just retry into the same failure).

For Z.AI: the opposite — it works with your GLM **Coding Plan** API key
(the same key Hermes already uses for inference), because the quota
endpoint reads that key. A pay-as-you-go Z.AI key returns no windows and
is not detected as a halt unless its error text matches a usage-limit message.

GitHub Copilot uses the Copilot login Hermes already has.

## "Can I use this with other providers?"

Four are supported today: Anthropic (Claude Pro/Max), OpenAI Codex
(ChatGPT plan), Z.AI (GLM Coding Plan), and GitHub Copilot. Anything else is
never detected as a halt, by design, though it can still be a fallback route.
Adding one needs a few edits in `limits.py` — see
[`limitations.md`](limitations.md).

## "The plugin doctor shows a WARN about provides_hooks"

```
WARN: registration adds hook 'transform_api_error_classification' not listed in provides_hooks
```

Means `plugin.yaml`'s `provides_hooks:` list doesn't match what
`register()` actually calls `ctx.register_hook()` with in `__init__.py`.
The plugin registers FOUR hooks (the classifier transform, and the error,
turn-start and successful-call observers); all must be listed. If you've edited
either file, make sure they agree. The shipped version of this plugin has them in sync; this
warning should only appear if you're modifying the plugin.

## "I want to test it without waiting for a real Claude usage limit"

You can dry-run the scheduling half directly:

```bash
cd "$HERMES_HOME/plugins/hermes-autoretry-limit"
python -c "
import sys; sys.path.insert(0, '.')
from datetime import datetime, timedelta, timezone
from schedule import schedule_resume_job
resume_at = datetime.now(timezone.utc) + timedelta(minutes=2)
print(schedule_resume_job(session_id='test-session-123', resume_at=resume_at))
"
hermes cron list   # should show the scheduled job
hermes cron remove <job_id>   # clean up afterwards
rm "$HERMES_HOME"/scripts/autoresume_test-session-123-*.py
```

This exercises the real `hermes cron create` path without needing to
actually exhaust your usage. It writes no marker, so if the job does fire it
reports `obsolete` and resumes nothing. There is also a script for this; run it
with Hermes's own Python (`HERMES_PY` as set in
[`installation.md`](installation.md), step 6):

```bash
"$HERMES_PY" tests/dryrun_schedule.py
```

(Or the manual `python -c` form above from inside the plugin directory.)

## "The job keeps running every hour instead of resuming"

Look at the outcome in the job's output:

- `early`: the reset time hasn't come yet. Nothing was checked.
- `hop`: every configured provider is still closed (clock drift, or a provider
  re-capped), so it will check again in an hour until one opens. See the
  provider's usage page for the real window.
- `obsolete`: the session has moved on, was cancelled or has a newer job. This job
  retires.
- `resume_failed`: the resume ran and failed. The output shows why, and whether
  it will be tried again.
- `busy`: an earlier attempt started less than 55 minutes ago and hasn't reported
  its end, so this run left it alone.
- `expired`: the session had waited longer than `max_wait_hours`. Resume it by hand
  with the command in the output.
- `gave_up`: three attempts were cut off or failed. Resume the session by hand
  with the command in the output. If they were all cut off at the script timeout,
  see "A resume gets three attempts" in [`limitations.md`](limitations.md).

If you want it stopped entirely, see "Retries forever" in
[`limitations.md`](limitations.md).
