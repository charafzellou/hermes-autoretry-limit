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

4. **Check the logs directly.** The plugin logs under the logger name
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
expected Hermes cron behavior, not a bug in this plugin.

## "How do I check what's currently scheduled?"

```bash
hermes cron list
```

Look for a job named `hermes-autoretry-limit-<session-id>-<fire-epoch>-<random>`.
It runs every hour; runs before the reset do nothing. The `fire_at` in the
session's marker is the first run that may resume it.

A job retires itself once the session has resumed or moved on. Retired jobs are
hidden from `hermes cron list` but stay in `hermes cron list --all`, with their
output, until you remove them with `hermes cron remove <job_id>`. Their scripts,
`$HERMES_HOME/scripts/autoresume_<session-id>-*.py`, also stay; delete them once
no active job uses them.

## "How do I cancel a scheduled resume?"

```bash
hermes cron list                # find the job id
hermes cron remove <job_id>
```

Also delete the matching marker,
`$HERMES_HOME/plugins/hermes-autoretry-limit/state/<session_id>.json`. While it
exists and its `fire_at` is in the future, the plugin considers a resume
pending and won't schedule another for that session. Once that time has passed,
a leftover marker is harmless.

Deleting only the marker is enough to cancel the resume: at its next hourly run
the job finds nothing to do and retires. Don't remove a job while it is running a
resumed session: Hermes would stop that session too.

## "Will this resume EVERY halted session, or just the one I was in?"

Every session that halted with no usable fallback provider gets its own
independent scheduled resume, keyed by `session_id`. If you have several sessions
halted by the same account-wide usage cap (any supported provider), each
gets its own cron job, all resolving to roughly the same reopening time
(since it's the same account). They will fire independently
and each resume its own conversation — see [`limitations.md`](limitations.md)
for a note on what happens if several fire at almost the same moment.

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
  — this is a normal Hermes turn and will
  use tokens/usage exactly like any message you'd type yourself.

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
turn-start and successful-call observers); all must be listed. If you've edited either
file, make sure
they agree. The shipped version of this plugin has them in sync; this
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
- `resume_failed`: the resume ran and failed. The output shows why, and whether
  it will be tried again.
- `busy`: an earlier attempt started less than 55 minutes ago and hasn't reported
  its end, so this run left it alone.
- `gave_up`: three attempts were cut off or failed. Resume the session by hand
  with the command in the output. If they were all cut off at the script timeout,
  see "A resume gets three attempts" in [`limitations.md`](limitations.md).

If you want it stopped entirely, see "Retries forever" in
[`limitations.md`](limitations.md).
