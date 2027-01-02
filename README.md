# hermes-autoretry-limit

A Python plugin for [Hermes Agent](https://github.com/NousResearch/hermes-agent)
that automatically resumes a session after a subscription usage limit or rate
limit window clears: Claude Pro/Max (Anthropic OAuth), OpenAI Codex (ChatGPT
plan), Z.AI GLM Coding Plan or GitHub Copilot.

If you drive Hermes with a provider subscription, you may have hit this: mid-session,
the provider says you're out of usage (5-hour or weekly window), and your
Hermes session just... stops, after burning up to 3 retries x 600 s of
"Rate limited. Waiting 600s" on a window that is closed for hours. You have
to remember to come back and manually resume it once the window resets.

This plugin watches for exactly that failure, stops Hermes immediately
(no repeated retries) and lets it switch to your next fallback provider with
usage left. If there is none, it works out when a provider reopens (from the
provider's own usage API where there is one) and schedules Hermes to resume the
session at that moment via Hermes's built-in cron scheduler, repeating every
window until the turn succeeds.

```mermaid
flowchart TD
    A[Provider call fails] --> B{Subscription<br/>usage limit?}
    B -- No --> C[Hermes handles the error as usual]
    B -- Yes --> D[Hermes stops retrying]
    D --> E{Later fallback provider<br/>with usage left?}
    E -- Yes --> F[Hermes switches to it<br/>in the same turn]
    E -- No --> G[Schedule an hourly job,<br/>timed to the first<br/>provider to reopen]
    G --> H{Any provider<br/>open?}
    H -- "No: check again in an hour" --> H
    H -- Yes --> I[Resume the session]
    I -- Success --> J[Job retires]
    I -- "Usage limit hit again" --> D
    I -- "Failed or cut off:<br/>up to 3 attempts" --> H
```

If you continue the session yourself in the meantime, the pending resume is
cancelled.

## Status

Version 0.5.0. Working and in use by its author, but young. v0.2.0 added multi-provider support (Anthropic,
OpenAI Codex, Z.AI GLM Coding Plan) and the infinite-resume chain. v0.3.0 added
GitHub Copilot, failover to the next provider with usage left before waiting,
and a month-long Copilot bench once its allowance is spent. v0.4.0 makes waiting
sturdier: one hourly job per session that a failed check can't stop, up to three
tries for a resume that fails or is cut off, a resume message that explains the
interruption, and providers that count as open again as soon as a call succeeds.
v0.5.0 adds `hermes autoretry status` and `cancel`, desktop notifications, a
maximum wait, spacing between sessions that resume together, retries when a job
can't be created, clean-up of old jobs, and a resume when a fallback doesn't work.

The unit tests run on Windows, macOS and Linux (Python 3.11 and 3.14) for every
push to `main` and every pull request. The end-to-end test
with a real Hermes was last run on macOS; earlier versions were also tested that
way on Windows, but never on Linux.

## Retry behaviour

- On a confirmed usage-window halt, the plugin makes Hermes stop after the
  first failed attempt, with no 3 x 600 s retry loop. Credential rotation and
  fallback providers still get their chance first.
- Each provider reopens when its blocking window does: the latest reset
  among its exhausted windows. If the weekly window is full, waiting for the
  5-hour reset would just fail again, so the weekly reset wins. With several
  providers configured, the resume is scheduled for whichever reopens first.
- Sessions stopped by the same limit resume at least 5 minutes apart, not all at
  once.
- The resumed session loads the plugin too; if it hits the limit again, the
  next resume is scheduled automatically. This repeats every window until the
  turn succeeds.
- If a scheduled resume fires while every configured provider is still closed
  (clock drift, provider re-cap), the same cron job checks again every hour. A
  check that fails, crashes or is missed doesn't stop the next one. The job
  retires itself once the session has resumed or moved on.
- The resume itself runs inside the cron script, so Hermes's script timeout (one
  hour by default) also caps a resumed run. A resume that fails or is cut off is
  tried again about an hour later, up to 3 times per halt. After that, the job's
  output gives the command to resume by hand.
- If the job can't be created, the plugin tries again every 5 minutes while Hermes
  runs.
- Retired jobs, their output and their scripts are removed once they are at least a week old, the next time another resume job finishes.

## Commands and settings

| Command | What it does |
|---|---|
| `hermes autoretry status` | Shows waiting sessions, their next check and the providers counted as closed |
| `hermes autoretry cancel <session id>` | Cancels one session's resume (the beginning of the ID is enough) |
| `hermes autoretry cancel --all` | Cancels the resume of every waiting session |

| Setting | Default | Meaning |
|---|---|---|
| `max_wait_hours` | `744` (31 days) | Longest wait before a session is no longer resumed; `0` means no maximum |
| `notify` | `desktop` | Where to tell you that a session waits, was resumed or won't be: `desktop`, `off`, or a platform set up in Hermes, such as `telegram` |

```bash
hermes config set plugins.entries.hermes-autoretry-limit.settings.max_wait_hours 48
```

Details: "Settings" in [`docs/limitations.md`](docs/limitations.md).

## What "automatic resume" actually means

For CLI/TUI sessions, the original Hermes process already exited (or
returned control to you) the moment the turn failed: there's no live
process left to un-block.

So this plugin doesn't revive your old terminal window; it starts
a new `hermes` process at reset time that resumes the session's
saved conversation state (`hermes chat --resume <id>`). You'll
see a new Hermes invocation happen on its own, picking up your
conversation, not your original window unfreezing.

## Provider failover

When a subscription window closes, the plugin first lets Hermes switch the
current turn to the next provider in your `fallback_providers` chain that
still has usage. Only when every provider is exhausted does it schedule a
resume, at the earliest moment any of them reopens.

Configure the chain with `hermes fallback add` (order = try order), e.g.:

    fallback_providers:
      - {provider: openai-codex, model: <codex model>}
      - {provider: zai,          model: <glm model>}
      - {provider: copilot,      model: <copilot model>}

Usage is read from each provider's usage API (Anthropic, Codex, Z.AI).
Copilot is a monthly plan: it is tried while it has allowance, but once it
reports `quota_exceeded` it is benched until the 1st of next month 00:00 UTC.
Neither the plugin nor Hermes's fallback walk sends it a request until then.
A successful Copilot call, for example as your primary, also lifts the bench.
Bought extra premium requests? Delete the `"copilot"` entry from
`state/provider_halts.json` in the plugin folder to lift the bench early.
When the primary reopens, Hermes switches back to it at the start of the
next turn.

If a fallback turns out not to work, for example because it isn't set up in Hermes
or its login was revoked, the plugin schedules a resume after all and names the
fallback in the notification.

## Install

Clone the repository into your Hermes plugins folder. The directory name must be
`hermes-autoretry-limit`. Find your Hermes home with `hermes doctor | grep -i home`
and set `HERMES_HOME` to it if it is not already set.

```bash
git clone https://github.com/charafzellou/hermes-autoretry-limit \
  "$HERMES_HOME/plugins/hermes-autoretry-limit"
hermes plugins enable hermes-autoretry-limit
hermes plugins doctor hermes-autoretry-limit

# the cron scheduler must be running, or nothing will fire
hermes cron status
hermes gateway install   # if it is not running; or: hermes gateway run
```

Plugins take effect for sessions started after you enable them. A session that is
already running is not covered.

## Update

```bash
git -C "$HERMES_HOME/plugins/hermes-autoretry-limit" pull
```

Waiting sessions are kept in `state/` inside the plugin folder, which git ignores.
A usage limit hit while Hermes is reloading plugins can be missed (see
[`docs/limitations.md`](docs/limitations.md)).

## Requirements

- Hermes Agent with plugin support (`hermes plugins` command available).
- One of the supported subscription logins:
  - Claude Pro/Max: `hermes auth add anthropic` (OAuth, not an API key).
  - OpenAI Codex / ChatGPT plan: Codex OAuth (the same login Hermes's `/usage`
    command reads).
  - Z.AI GLM Coding Plan: `GLM_API_KEY` / `ZAI_API_KEY` (or
    `hermes auth add zai`), using the dedicated Coding Plan endpoint
    (`https://api.z.ai/api/coding/paas/v4`; China:
    `https://open.bigmodel.cn/api/coding/paas/v4`). Quota is read from
    `/api/monitor/usage/quota/limit` on the same region's origin.
  - GitHub Copilot: the Copilot login Hermes already uses. It has no usage API;
    a spent allowance is detected from the error text.
- Hermes's cron scheduler actually running (`hermes gateway install` or
  `hermes gateway run`). Otherwise, scheduled resume jobs are queued but
  never fire.

## Disabling

```bash
hermes autoretry cancel --all    # first: a queued job still resumes its session
hermes plugins disable hermes-autoretry-limit
```

The queued jobs retire at their next hourly run. To delete the plugin directory
before that, remove them yourself with `hermes cron list` and
`hermes cron remove <job_id>`.

## Tests

```bash
uvx pytest tests -q -p no:cacheprovider
```

The unit tests use a stand-in for Hermes and no network. The scripts that need a
real Hermes (`tests/e2e_failover.py`, `tests/hermes_integration_check.py`,
`tests/probe_usage.py`) are described in
[`docs/installation.md`](docs/installation.md).

## Project structure

| Path | Contents |
|---|---|
| `__init__.py` | Hook handlers, resume logic, CLI registration |
| `limits.py` | Usage limit detection and usage API lookups |
| `failover.py` | Choice between a fallback provider and waiting |
| `schedule.py` | `hermes cron` jobs |
| `state.py` | State files |
| `cli.py`, `notify.py` | `hermes autoretry` command and notifications |
| `openspec/` | Specifications (`specs/`) and archived changes, planned with OpenSpec |

## Docs

- [`docs/how-it-works.md`](docs/how-it-works.md): the full mechanism: hook
  timing, classification, the usage API call, cron scheduling, dedupe.
- [`docs/architecture.md`](docs/architecture.md): file-by-file breakdown
  and data flow diagram.
- [`docs/installation.md`](docs/installation.md): step-by-step setup,
  verification commands, and expected output.
- [`docs/faq-and-troubleshooting.md`](docs/faq-and-troubleshooting.md):
  common questions, failure modes, and how to debug them.
- [`docs/limitations.md`](docs/limitations.md): what this plugin
  deliberately does NOT do, and known edge cases.

## License

GNU Affero General Public License, version 3 or (at your option) any later
version (`AGPL-3.0-or-later`). See [`LICENSE`](LICENSE) for the full text.
