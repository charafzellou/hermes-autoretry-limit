# How it works

This document walks through the full mechanism, in the order events
actually happen, with references to the exact hook names and API calls
involved.

## 1. The trigger: Hermes's plugin hooks

Hermes Agent ships a documented plugin-hook system (see Hermes's own
`website/docs/user-guide/features/hooks.md`, or `hermes hooks` in a running
install). For every failed provider attempt, two hooks fire — in this order,
in the same process and thread (`agent/turn_api_error.py`):

1. `transform_api_error_classification` (Transform) — runs FIRST, inside
   Hermes's error classifier, before Hermes decides how to recover. A
   callback returns `None` (decline; Hermes classifies normally) or a dict:
   `{"reason", "retryable", "should_compress", "should_rotate_credential",
   "should_fallback", "message"}`.
2. `api_request_error` (Observer) — fires after classification with the
   failure's details as keyword arguments. Relevant payload fields:

   | field | meaning |
   |---|---|
   | `provider` | which provider the failed call was to, e.g. `"anthropic"` |
   | `model` | the model that was being called |
   | `session_id` | the Hermes session this turn belongs to |
   | `reason` | Hermes's classification of the failure |
   | `retryable` | whether Hermes's classifier thinks retrying could work |
   | `retry_count` / `max_retries` | which attempt this is, out of how many |
   | `platform` | `cli`, `tui`, `telegram`, etc. |

   Whatever the callback returns is ignored — Hermes's own
   retry/backoff/fallback logic runs independently of the observer.

A third hook, `post_api_request` (Observer), fires after a successful call. The
plugin uses it to cancel a pending resume once the session is progressing again,
and to clear the halt record of the provider that answered. A fourth,
`pre_llm_call` (Observer here: the plugin returns nothing), fires when a turn
starts. The plugin uses it to recognise the turn of its own resume attempt. A
fifth, `on_session_end` (Observer), fires when a turn ends, despite its name. The
plugin uses it to notice that no fallback took over.

`hermes-autoretry-limit` registers against all five:
`on_transform_api_error_classification()`, `on_api_request_error()`,
`on_pre_llm_call()`, `on_post_api_request()` and `on_session_end()` in
`__init__.py`.

## 2. Decision: is this actually a usage-window halt?

Every failed attempt goes through `limits.classify_halt()` (in `limits.py`):

1. **Provider check.** The payload's `provider` (e.g. `anthropic`,
   `openai-codex`, `zai`/`glm`/`z.ai`/`zhipu`, `copilot`/`github-copilot`) is
   normalized through
   `_PROVIDER_ALIASES`. Anything else → decline (`None`).

2. **Status check.** HTTP 429, or error text matching the provider's
   usage-limit signature (`_TEXT_SIGNATURES`: Anthropic "usage limit",
   Codex `usage_limit_reached`, Z.AI codes `1308`/`1310`, Copilot
   `quota_exceeded`). Otherwise → decline (a plain 5xx or a bad request is
   none of our business). Copilot is decided here: matching text is a halt
   until the 1st of next month 00:00 UTC, and a 429 without it is declined.
   The next two steps apply to the other providers.

3. **Usage API check.** The provider's usage windows are fetched (60 s
   cache; failures → empty list). If an applicable window is exhausted
   (>= 99 % used), this is a **halt**, and the resume time is the LATEST
   reset among those windows — the *blocking* window. If your weekly
   window is full, the 5-hour reset is useless (the turn would fail again),
   so the weekly reset wins. Anthropic's per-family weekly windows
   ("Opus week", "Sonnet week") only count when the session's model is in
   that family.

4. **Text fallback.** If the usage API shows nothing exhausted but the error
   text matches a signature, the reset time is parsed from the message via
   Hermes's own `agent.retry_utils.reset_delay_from_message`
   ("resets in 4hr", `resets_in_seconds`, ...). Nothing parseable → first
   re-check in 30 minutes. The reopening time is never set less than
   2 minutes away.

5. **Nothing matches → decline.** A short per-minute throttle is left to
   Hermes's normal retry/backoff, exactly as without the plugin.

When the transform declines, Hermes classifies normally and nothing else
happens. When it accepts, it returns a fail-fast verdict:

```python
{"reason": "billing", "retryable": False, "should_rotate_credential": True,
 "should_fallback": True,
 "message": "<provider> subscription usage limit reached (reopens ~YYYY-MM-DD HH:MM). "
            "hermes-autoretry-limit: switching to the next fallback provider if one "
            "has usage left, otherwise resuming this session automatically."}
```

`billing` is deliberate: it is the one built-in reason that (a) is outside
Hermes's `RETRYABLE_CLIENT_REASONS`, so `retryable: False` actually stops
the retry loop instead of burning 3 x 600 s Retry-After waits, and (b) still
lets Hermes rotate credentials and try fallback providers first. The cost is
cosmetic: Hermes may print its billing-guidance text under our message.

The accepted halt is also stashed in memory, keyed by provider, for the
observer hook that fires milliseconds later.

## 2b. Failover before waiting

Example: primary anthropic, then `fallback_providers` = [openai-codex, zai, copilot].

```
Claude 429 (usage window)  -> transform: billing/fail-fast/should_fallback (unchanged)
                           -> observer: record halt(anthropic, reset)
                                        plan_after_halt: is codex|zai|copilot (routes AFTER anthropic) usable?
                                          yes -> mode "failover": log, schedule NOTHING
                                                 (Hermes switches the turn to that route right now)
                                          no  -> mode "wait": ONE hourly cron job timed to
                                                 min(reopen epoch of every route), min +120 s
                                                 (none if that is beyond max_wait_hours)
Codex then halts mid-turn  -> same thing, considering only routes after codex (zai, copilot)
Turn failed after all      -> on_session_end: no fallback answered -> mode "wait", and the job
                              ignores the fallbacks that failed (marker: skip_routes)
Any successful API call    -> post_api_request deletes state/<sid>.json, so a queued job just retires,
                              and clears that provider's halt record if the record is older
                              (calls made by the job's own resume attempt keep the marker)
Cron fires (every hour)    -> run_scheduled_resume(sid, job_name):
                                no marker / already resumed / newer job -> retire, "obsolete"
                                attempt still running (<55 min, no end reported) -> "busy"
                                3 attempts already cut off -> retire, "gave_up"
                                waited longer than max_wait_hours -> retire, "expired"
                                >120 s before marker fire_at -> "early" (same job runs again in an hour)
                                no route usable -> "hop" (same job runs again in an hour)
                                else -> count the attempt, `hermes chat --resume sid` (starts on the
                                        primary; Hermes walks the chain to the open route)
                                          succeeded -> delete marker, retire, "resumed"
                                          failed -> "resume_failed" (tried again in an hour, 3 in total)
Next turn, Claude reopened -> Hermes restore_primary_runtime switches back (native)
```

The plugin never switches providers itself: the fail-fast `billing` verdict
already makes Hermes walk its own `fallback_providers` chain, and the plugin
only decides whether a resume is needed. Every halt is recorded in
`state/provider_halts.json` until it expires or a newer call to that provider
succeeds; a route counts as usable when it has no future reopen time recorded
there and, for providers with a usage API, no exhausted window that applies to its
model. Unknown usage (no usage API, or a failed lookup) counts as usable. Only
routes AFTER the halted one count, because Hermes walks the chain forward within a
turn. Copilot has no usage
API, so it is usable unless it halted; a Copilot halt benches it until the
1st of next month 00:00 UTC (see [`limitations.md`](limitations.md)).

## 3. Finding the real reset time: each provider's own usage API

`limits.fetch_windows()` reads the windows for the canonical provider:

- **`anthropic`** — Hermes's own helper
  (`from agent.account_usage import fetch_account_usage`),
  which authenticates with your stored Anthropic OAuth credentials and calls
  `https://api.anthropic.com/api/oauth/usage`. Windows: "Current session"
  (5-hour), "Current week", "Opus week", "Sonnet week" — each with
  `used_percent` and `reset_at`.
- **`openai-codex`** — the same Hermes helper, which calls the ChatGPT
  backend usage API with your Codex credentials. Windows: "Session"
  (5-hour), "Weekly".
- **`zai`** — no Hermes fetcher exists, so the plugin calls
  `GET https://api.z.ai/api/monitor/usage/quota/limit` (China:
  `https://open.bigmodel.cn/...`) itself, with your Coding Plan key as
  `Authorization: Bearer <key>` (raw-key fallback for legacy). The
  `data.limits[]` rows map `unit=3, number=5` to the 5-hour window and
  `unit=6, number=1` to the weekly window; `nextResetTime` is epoch
  milliseconds. `TIME_LIMIT` rows are the monthly MCP-tool budget and are
  ignored (they don't gate chat). The quota URL is always on the same
  official origin as your configured Coding Plan endpoint — a custom or
  unknown host falls back to `api.z.ai`, so your key never goes anywhere else.
- **`copilot`** — no usage API is read. A halt is detected from the error text
  and lasts until the 1st of next month 00:00 UTC.

This is strictly more accurate than trusting whatever hint (if any) rode
along in the failed turn's error body — it's a live, authoritative account
query, not a guess.

## 4. Scheduling the resume: Hermes's own cron system, checking every hour

With a concrete resume time, `schedule.py` does two things:

1. **Writes a tiny resume script for this job** to `$HERMES_HOME/scripts/`
   (Hermes's own convention for cron-runnable scripts). The script only loads
   the plugin and calls `run_scheduled_resume()`, which does NOT blindly
   resume. Each time it fires:

   - **No marker, already resumed, or the marker names a newer job** → retires
     the job and exits (`obsolete`). It waits 10 seconds and looks again before
     deciding a marker is missing, in case the job was only just created.
   - **An earlier attempt started less than 55 minutes ago and never reported its
     end** → exits (`busy`), because it may still be running, for example after a
     gateway restart.
   - **Three attempts were already used** → deletes the marker, prints the manual
     resume command and retires the job (`gave_up`).
   - **The session has waited longer than `max_wait_hours`** (31 days unless
     changed) → deletes the marker, prints the manual resume command and retires
     the job (`expired`).
   - **More than 2 minutes before the marker's `fire_at`** → exits (`early`).
     These are the hourly runs ahead of the reset; they make no usage or LLM call.
   - **Any configured route usable** → counts an attempt in the marker, then runs
     `hermes chat -q "<resume message>" --oneshot --resume <session_id> -Q`
     synchronously. Unknown usage counts as usable here too. If it succeeds, the
     marker is deleted and the job retires (`resumed`). If it fails, the job stays
     and tries again (see [section 6](#6-what-happens-when-a-provider-reopens)).
     The resumed session loads this plugin as well, so if the limit is hit again
     a new job takes over and this one retires.
   - **Every route closed** → exits (`hop`). The same job runs again in an hour.

   Hermes kills a `--no-agent` cron script's ENTIRE process tree after
   `cron.script_timeout_seconds` (default 3600 s), an in-progress
   `hermes chat --resume` included. Re-checking in separate short runs,
   instead of waiting inside one script, leaves a resume that full hour. Hermes
   keeps a recurring job going by itself, so a check that fails, crashes, is
   killed or is missed while the computer sleeps doesn't stop the next one.

   Retiring uses `hermes cron edit <job> --repeat 1`, which lets the current run
   finish and keeps its output. `hermes cron remove` would kill the run, and the
   session it had just resumed.

2. **Registers the hourly cron job** via Hermes's documented CLI:

   ```bash
   hermes cron create "<minute> * * * *" --timezone UTC \
     --name hermes-autoretry-limit-<session>-<fire_epoch>-<random> \
     --script autoresume_<session>-<fire_epoch>-<random>.py \
     --no-agent --deliver local --failure-deliver local
   ```

   `--no-agent` means the job doesn't spend an LLM call of its own — it just
   runs the script and delivers its stdout. `<minute>` is the UTC minute of the
   resume time plus a buffer, rounded up, so one of the hourly runs lands right
   after the reset. If another waiting session's job is less than 5 minutes away
   on the clock face, the job moves on in steps of 5 minutes, so that sessions
   stopped by the same limit don't resume all at once. The minute is reserved in
   `state/.slots` while the job is being created. The 60-second buffer
   (`RESUME_BUFFER_SECONDS` in `schedule.py`) covers server-side clock
   drift: firing a minute late is harmless, firing early would just
   re-trigger the same "usage limit reached" error and waste the cron run.
   `--failure-deliver local` keeps a crashed check from spamming FAILURE
   notices. Job names are unique, because the marker uses the name to say which
   job owns the session. There is no `--interpreter`: Hermes picks a Python that
   can import Hermes, which the script needs to read your fallback chain and
   usage windows.

The plugin shells out to the `hermes cron create` CLI rather than importing
Hermes's internal `cron/jobs.py` functions directly — the CLI is Hermes's
stable, documented surface, and staying on it means this plugin should keep
working across Hermes upgrades without needing to track internal refactors.

If the command fails twice in a row, the plugin stores the marker without a job
(`unscheduled`) and keeps trying every 5 minutes in a background thread, for the
original resume time or for right now if that has passed. Before each try it
claims the marker, so that two Hermes processes never create two jobs.

The command also succeeds when no scheduler is running, and only prints a warning.
The plugin logs that warning and notes it in the marker for
`hermes autoretry status`.

## 5. Deduping and the infinite loop

The plugin keeps a marker file at `state/<session_id>.json`. Unlike a
one-shot "already scheduled" flag, the marker only blocks until its recorded
`fire_at` has passed. After that, the next halt schedules a new resume, whose job
takes over the marker.
A successful call in the session deletes the marker, so a job still queued for
it retires at its next run without resuming anything.

That is the whole infinite loop:

- Session hits the limit with no fallback usable → halt detected → Hermes
  stops retrying → resume scheduled for the earliest reopening.
- At that time, the script resumes the session.
- If the session's next turn hits the limit again (window re-exhausted, or a
  longer window is now the blocker), the marker is stale → new halt → next
  resume scheduled. Repeat forever, one failed API call per cycle.
- The hourly checks cover a reset time that turned out to be wrong: they go on
  until a route actually opens.

The marker records `session_id`, `provider`, the detection `source`, `mode`,
`reset_at`, `fire_at`, the cron `job_id` and `job_name`, `platform`, when it was
scheduled, and, once a resume has been tried, `attempts` and the `attempt_*` fields
of a running attempt. `hermes autoretry status` shows the useful part of it.

## 6. What happens when a provider reopens

At the scheduled time, Hermes's cron scheduler (which requires
`hermes gateway install` or `hermes gateway run` to be running — see
[`installation.md`](installation.md)) runs the generated resume script. If a
route is usable, it starts a brand-new
`hermes chat --resume <session_id>` process, which:

- Loads the session's full prior conversation history from Hermes's
  session store.
- Sends one new turn, built by `_resume_prompt()` in `__init__.py`, so the model
  knows it was cut off and how long ago:

  > This session was interrupted by a usage limit at 2026-12-26 14:05 +0100 and
  > resumed automatically at 2026-12-26 17:01 +0100. My last request still
  > stands, even if a notice above says it was not processed or asks me to send
  > it again. Your last step may be incomplete. Check the current state of files
  > and running processes before continuing, and don't repeat finished work. If
  > the task was already complete, say so and stop.

  The first time is left out if the marker doesn't have it. The notice is the
  one Hermes adds to the conversation when a turn fails.
- Starts on the primary provider; if that is still closed, Hermes walks the
  fallback chain to the open one.

If the attempt fails, or Hermes stops it at the script timeout, the same job
tries again at a later hourly run: up to 3 attempts per halt, counted before each
launch. The message of a repeated attempt adds "The previous automatic attempt to
resume it was cut off." Runs that find every route closed don't count.

Normally any successful call deletes the marker, which would leave nothing to
retry from when an attempt dies halfway. So the marker stores the message being
sent, `pre_llm_call` notes the ID of the turn that starts with it, and successful
calls from that turn leave the marker alone. A call from any other turn means you
have continued the session yourself, and there are no more attempts.

Every failure is printed with the exact command to resume manually
(`hermes --resume <session_id>`). After the third one the job retires: right away
if the attempt reported its failure (`resume_failed`), or at the next run if it
was killed (`gave_up`).

## 7. Telling you, and cleaning up

`notify.py` sends a notification when a session starts waiting, when its job could
not be created, when a resume has finished and when a session won't be resumed.
From the hooks it does so in a background thread, so the Hermes turn doesn't wait;
the cron job waits for it, for at most 10 seconds.

Each job the plugin retires is recorded in `state/.retired`. At the end of a run
that finishes its work, jobs recorded more than 7 days ago are removed with
`hermes cron remove`, at most 10 at a time, and then their scripts. A job that a
marker still names is never removed.

## Summary diagram

```
 Hermes turn fails (usage limit)
              │
              ▼
 on_transform_api_error_classification
   limits.classify_halt()
      supported provider?
      status 429 or usage-limit text?
      blocking window in the usage API, or matching text?
              │ halt → stash + fail-fast verdict (billing)
              │        (else: decline, Hermes handles it)
              ▼
 on_api_request_error (observer)
   record halt: state/provider_halts.json
   usable route after the halted one?  ── yes ──► Hermes switches to it, nothing scheduled
              │                                   (turn fails anyway: continue below)
              │ no
              ▼
   resume already pending?  ── yes ──► no-op
              │ no
              ▼
   beyond max_wait_hours?  ── yes ──► nothing scheduled, notify
              │ no
              ▼
   pick a minute 5 min away from other waiting sessions
   write $HERMES_HOME/scripts/autoresume_<sid>-<fire_epoch>-<random>.py
   hermes cron create "<minute> * * * *" --script ... --no-agent
     (hourly; one run lands just after the earliest reopening)
   marker written: state/<sid>.json, notify
     (creation failed: marker without a job, tried again every 5 min)
              │
              ▼
        ... time passes ...      (a successful call deletes the marker)
              │
              ▼
   cron scheduler fires the script every hour (needs gateway running)
              │
              ▼
   marker still current? ── no ──► retire the job, exit
              │ yes
              ▼
   earlier attempt still running? ── yes ──► exit; same job runs again in an hour
              │ no
              ▼
   3 attempts used, or waited too long? ── yes ──► retire the job, print the manual command, notify
              │ no
              ▼
   reset time reached? ── no ──► exit; same job runs again in an hour
              │ yes
              ▼
   any route usable? ── no ──► exit; same job runs again in an hour
              │ yes (unknown usage counts as usable)
              ▼
   hermes chat --resume <sid>  (brand-new process)
              │
              ├── failed or killed ──► same job tries again in an hour or two
              │ succeeded: retire the job, notify
              ▼
   your session continues — and re-arms the chain on the next halt
```
