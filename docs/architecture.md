# Architecture

## File map

This repository **is** the plugin directory — the repo root is what you
clone into `$HERMES_HOME/plugins/hermes-autoretry-limit/`.

```
hermes-autoretry-limit/   (repo root == plugin dir)
├── __init__.py            Hooks + glue: transform_api_error_classification
│                           (fail-fast verdict), api_request_error (record halt,
│                           failover-or-wait decision, schedule the resume),
│                           pre_llm_call (recognise our own resume attempt),
│                           post_api_request (cancel a queued resume),
│                           on_session_end (no fallback took over), the
│                           Copilot monthly-skip wrapper, background retries of
│                           failed scheduling, run_scheduled_resume.
├── limits.py              Provider knowledge: alias tables, per-provider
│                            usage-window fetchers (incl. Z.AI quota API),
│                            blocking-window selection, error-text signatures,
│                            monthly providers (Copilot) and their reset.
├── failover.py             Pure routing logic: routes from config.yaml
│                            (primary + fallback_providers), failover vs wait.
├── state.py                On-disk JSON shared by all Hermes processes: resume
│                            markers, provider halts, job minutes and retired
│                            jobs, changed under a lock.
├── schedule.py              Scheduling: writes the thin per-job resume
│                            script; creates, retires and removes the hourly job.
├── notify.py               Desktop notifications, or messages through `hermes send`.
├── cli.py                  The `hermes autoretry` command (status, cancel).
├── plugin.yaml               Plugin manifest Hermes reads at discovery time.
├── .github/workflows/tests.yml  Unit tests on Windows, macOS and Linux.
├── tests/
│   ├── conftest.py             Loads the repo root as `autoresume_plugin`.
│   ├── test_limits.py          Unit tests: aliases, Z.AI payload parsing,
│   │                             blocking-window selection, classify_halt.
│   ├── test_failover.py        Unit tests: route loading, failover/wait plan.
│   ├── test_state.py           Unit tests: markers, halts, parallel processes.
│   ├── test_hooks.py           Unit tests: hooks, dedupe, run_scheduled_resume.
│   ├── test_cli.py            Unit tests: the `hermes autoretry` command.
│   ├── test_notify.py         Unit tests: notification commands and failures.
│   ├── test_monthly.py         Unit tests: Copilot monthly-skip wrapper.
│   ├── test_schedule.py        Unit tests: cron argv, job id, generated script.
│   ├── test_hermes_env.py      Unit tests: finding Hermes for the scripts below.
│   ├── hermes_env.py           Shared by them: finds Hermes, loads the plugin.
│   ├── hermes_integration_check.py  Real-Hermes classifier round-trip + wrapper
│   │                             check (run with Hermes's own Python, not pytest).
│   ├── e2e_failover.py         End-to-end run of the real `hermes` binary in a
│   │                             throwaway HERMES_HOME against
│   ├── fake_provider_server.py   this local fake provider.
│   ├── probe_usage.py          Read-only live probe of the usage APIs.
│   └── dryrun_schedule.py      Real `hermes cron create` dry-run + cleanup.
├── docs/                          This documentation set.
└── state/                          Created at runtime (see "State on disk");
                                     gitignored, not in the repo.
```

Deliberately small — see `limitations.md` for what was left out on purpose.

## Why these files

The split follows the plugin's concerns:

- `__init__.py` — **hooks and glue**: depends on Hermes's plugin-hook system
  (`register_hook`), stashes halts between the transform and observer
  callbacks, and is the only module that imports its siblings.
- `limits.py` — **provider knowledge**: the only file that knows about
  Anthropic/Codex/Z.AI/Copilot APIs and error texts. Depends on Hermes's
  account-usage helper and (lazily) httpx. Pure-ish: everything except the
  fetchers is unit-testable without network.
- `failover.py` / `state.py` — **decision and memory**: pure functions over
  the config dict and small JSON files; dependencies are passed in.
- `schedule.py` — **scheduling**: depends only on the **`hermes cron
  create` / `edit` / `remove` CLI** and the filesystem (`$HERMES_HOME/scripts/`) — the only
  place this plugin writes to your Hermes install outside its own folder.
- `notify.py` / `cli.py` — **talking to you**: notifications and the
  `hermes autoretry` command. Neither changes a job.

Keeping them separate means you can unit-test the classification logic
(`tests/test_limits.py`) and hook wiring (`tests/test_hooks.py`) without
calling Hermes or writing outside a temp directory — which is exactly what the
test suite does.

## Data flow

See the diagram in `how-it-works.md` (Summary diagram section) for the
full step-by-step flow. At a glance:

```
Hermes core                        this plugin                        Hermes CLI / OS
────────────                       ───────────                        ───────────────
turn fails (429)
  │
  ├─► transform_api_error_classification hook ──► on_transform_api_error_classification()
  │       │                                          │
  │       │                                          ├─► limits.classify_halt()  (pure fn:
  │       │                                          │      aliases, signatures, windows)
  │       │                                          ├─► limits.fetch_windows_cached() ──►  Anthropic OAuth usage API
  │       │                                          │      (Hermes helper / Z.AI quota API)   Codex backend usage API
  │       │                                          │                                         Z.AI quota API
  │       │  verdict: billing / retryable=False      │
  │       ▼  (Hermes stops retrying)                 └─► stash halt in _PENDING[provider]
  │
  ├─► api_request_error hook ──► on_api_request_error()
  │                                    │
  │                                    ├─► record the halt  (state/provider_halts.json)
  │                                    ├─► failover.plan_after_halt()
  │                                    │      a later route is usable ──► stop here; Hermes switches to it
  │                                    ├─► resume already pending for this session? ──► stop here
  │                                    ├─► beyond max_wait_hours? ──► notify, stop here
  │                                    ├─► state.reserve_slot()  (5 min from other waiting sessions)
  │                                    ├─► schedule_resume_job()
  │                                    │      ├─► write resume script ────►  $HERMES_HOME/scripts/
  │                                    │      └─► hermes cron create  ────►  Hermes's cron store
  │                                    └─► write marker  (state/<sid>.json), notify
  │                                           creation failed? marker without a job, retried every 5 min
  │
  ├─► a turn starts: pre_llm_call hook ──► on_pre_llm_call()
  │                                    └─► if it is our own resume attempt, note its turn id in the marker
  │
  ├─► the turn ends: on_session_end hook ──► on_session_end()
  │                                    └─► left to Hermes, but failed without an answer? ──► schedule after all
  │
  └─► any later successful call: post_api_request hook ──► on_post_api_request()
                                       ├─► delete marker, unless the call is our own resume attempt's
                                       └─► clear the provider's halt record, if older than this call

  ... later, when the cron scheduler ticks ...

Hermes cron scheduler  ──►  autoresume_<sid>-….py  ──►  run_scheduled_resume()
  (every hour; needs           │
   gateway running)            ├─► no marker, already resumed, or newer job? ──► retire this job, exit
                               ├─► 3 attempts used, or waited too long? ──► retire this job, notify, exit
                               ├─► before the reset, or every route closed? ──► exit (runs again in an hour)
                               └─► hermes chat --resume <sid>   (brand-new process; retire on success,
                                            │                    try again in an hour on failure)
                                            ▼
                                  your session continues
```

## External dependencies

This plugin has **zero third-party Python dependencies**: it uses the Python
standard library, Hermes itself and, for desktop notifications, a tool of the
operating system.

| Dependency | Where it comes from | What it's used for |
|---|---|---|
| `agent.account_usage.fetch_account_usage` | Hermes core (`hermes-agent/agent/account_usage.py`) | Querying Anthropic's OAuth usage API and the Codex backend usage API for reset times |
| `hermes_cli.runtime_provider.resolve_runtime_provider` | Hermes core | Resolving the Z.AI key/base URL (Coding Plan endpoint) |
| `httpx` (lazy import) | Hermes's own dependency | Calling the Z.AI `/api/monitor/usage/quota/limit` quota endpoint |
| `agent.retry_utils.reset_delay_from_message` | Hermes core | Parsing reset hints from error text (fallback path) |
| `hermes_constants.get_hermes_home` | Hermes core | Resolving `$HERMES_HOME` correctly across platforms/profiles |
| `hermes cron create` (subprocess) | Hermes CLI | Scheduling the hourly resume job |
| `hermes cron edit --repeat 1` (subprocess) | Hermes CLI | Retiring that job without interrupting its current run |
| `hermes cron remove` (subprocess) | Hermes CLI | Removing jobs that retired over a week ago |
| `hermes chat --resume` (subprocess, started by `run_scheduled_resume`) | Hermes CLI | Actually resuming the session |
| `osascript` / `powershell.exe` / `notify-send` (subprocess) | macOS / Windows / Linux | Desktop notifications |
| `hermes send` (subprocess) | Hermes CLI | Notifications, if `notify` names a messaging platform |
| `hermes_cli.config.load_config` | Hermes core | Reading `model:`, `fallback_providers` (the failover routes) and the plugin's settings |
| `agent.chat_completion_helpers._should_skip_fallback_candidate` (**private**, wrapped) | Hermes core | Making Hermes's fallback walk skip a Copilot whose monthly allowance is spent |

Almost everything routes through Hermes's own documented CLI and public
helper functions, so the plugin should survive normal Hermes upgrades. The
one exception is the Copilot monthly-skip wrapper, which replaces a private
function. It is fail-open: if Hermes renames the function, the plugin logs a
warning and Copilot just gets one instant 402 per fallback walk.
`tests/hermes_integration_check.py` asserts the wrapped function's signature,
so re-run it after a Hermes upgrade.

## Plugin manifest (`plugin.yaml`)

```yaml
name: hermes-autoretry-limit
version: "<version>"
description: >
  ...
author: "..."
license: AGPL-3.0-or-later
provides_hooks:
  - transform_api_error_classification
  - api_request_error
  - pre_llm_call
  - post_api_request
  - on_session_end
```

`provides_hooks` is what Hermes's plugin doctor
(`hermes plugins doctor hermes-autoretry-limit`) checks against the hooks
your `register()` function actually registers, to catch a manifest that's
drifted out of sync with the code.

## State on disk

The only persistent state this plugin creates is:

- `state/<session_id>.json` — one marker per session with a resume
  scheduled (wait mode only). Contents: `session_id`, `provider`, `source`
  (how the reset time was found), `mode`, `reset_at` / `fire_at` (ISO 8601),
  `job_id` and `job_name` (the Hermes cron job that owns the session),
  `scheduled_at`, `platform`, and once a resume was tried, `attempts` (how many
  since the halt). While an attempt runs, or after it was killed:
  `attempt_started_at`, `attempt_prompt` and `attempt_turn`. A marker only blocks
  new scheduling until its `fire_at` time has passed. It is deleted as soon as the
  session makes a successful call outside a resume attempt, or an attempt
  succeeds, which makes any queued resume job retire without resuming. Without a
  job yet, it has `unscheduled` and `tried_at` in place of the job fields.
  `skip_routes` lists fallbacks that failed to take over; the job ignores them.
  `scheduler_missing` notes that no scheduler was running when the job was
  created. `hermes autoretry cancel` deletes it.
- `state/provider_halts.json` — `{provider: {reopens, recorded, request}}` for
  every recent halt: when it reopens, when the halt was recorded and which
  request hit it. Expired entries are ignored, and pruned at the next halt. A
  successful call removes its provider's entry if it began after the halt was
  recorded, or is the same request retried (e.g. on another credential). A
  Copilot entry otherwise lasts until the 1st of next month; delete it to lift
  the bench early.
- `state/.slots` — the minutes just given to jobs that are still being created.
  Entries count for 2 minutes; after that, the marker's `fire_at` does.
- `state/.retired` — `{job name: when it retired}`, so that the plugin can remove
  its own old jobs, and only those, after a week.
- `state/.lock` — held for a moment by whichever process is changing one of these
  files. Files are replaced in one step, so reading them needs no lock. The
  system frees the lock if a process dies, and after 2 seconds of waiting a
  change goes ahead without it. An existing marker is only changed by the job
  it names, so a marker your own progress deleted never comes back.
- `$HERMES_HOME/scripts/autoresume_<session_id>-<fire_epoch>-<random>.py` — the
  generated resume script, one per cron job. It only loads the plugin and
  calls `run_scheduled_resume`. NOT safe to delete while its job is
  active; removed a week after the job has retired.

None of these is tracked in git — `state/` is created on demand at
runtime and gitignored, so a fresh clone contains no runtime state at all.
