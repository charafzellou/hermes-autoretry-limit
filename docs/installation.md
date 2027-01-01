# Installation

## Prerequisites

1. **Hermes Agent** installed and working (`hermes --help` runs).
2. **A supported subscription login** — Claude Pro/Max (OAuth, not a raw API
   key), OpenAI Codex (ChatGPT plan), Z.AI GLM Coding Plan, or GitHub
   Copilot. For example, to check Anthropic:

   ```bash
   hermes auth list anthropic
   ```

   If you're not logged in: `hermes auth add anthropic`. See the README's
   Requirements section for the other providers.

3. **Hermes's cron scheduler running.** This is the single most common
   reason people think the plugin "isn't working" — the plugin will
   correctly detect the halt and queue the resume job, but nothing fires
   it unless a scheduler is ticking. Check:

   ```bash
   hermes cron status
   ```

   If it says the gateway/scheduler isn't running:

   ```bash
   hermes gateway install     # installs as a background service (recommended)
   # or, for a quick test:
   hermes gateway run         # runs in the foreground, blocks your terminal
   ```

## Step 1 — Find your Hermes home

```bash
hermes doctor | grep -i home
```

On most installs this is `~/.hermes`; on this project's original dev
machine (Windows) it resolved to `C:\Users\<you>\AppData\Local\hermes`.
Always trust what `hermes doctor` reports over any hardcoded guess — it
accounts for `$HERMES_HOME` overrides and multi-profile setups.

## Step 2 — Clone the plugin in

The repo root **is** the plugin directory, and Hermes derives the plugin's
lookup key from the directory name — so clone it into a directory named
exactly `hermes-autoretry-limit`:

```bash
git clone https://github.com/charafzellou/hermes-autoretry-limit \
  "$HERMES_HOME/plugins/hermes-autoretry-limit"
```

(A symlink to a local clone also works, if you'd rather develop against
your working copy and have changes picked up without re-cloning:

```bash
ln -s "$(pwd)" "$HERMES_HOME/plugins/hermes-autoretry-limit"
```

Note: symlinks may behave differently on Windows depending on your shell —
`mklink /D` in cmd.exe, or just copy the directory if in doubt.)

## Step 3 — Enable it

```bash
hermes plugins enable hermes-autoretry-limit
```

Expected output:

```
✓ Plugin hermes-autoretry-limit enabled. Takes effect on next session.
```

## Step 4 — Verify it loads cleanly

```bash
hermes plugins doctor hermes-autoretry-limit
```

Expected output:

```
Plugin Doctor:
<path>\hermes-autoretry-limit
  manifest: hermes-autoretry-limit <version> (standalone)
  OK: runtime discovery, manifest parsing, import, and registration passed
  registrations: 0 tool(s), 5 hook(s)
```

If you instead see a `WARN: registration adds hook '...' not listed in
provides_hooks` — that means `plugin.yaml`'s `provides_hooks:` list and the
`ctx.register_hook(...)` call in `__init__.py` have drifted apart. In the
shipped version they match (the same five hooks in both places); if you've
edited the plugin, keep them in sync.

## Step 5 — Confirm the plugin appears as enabled

```bash
hermes plugins list --plain --no-bundled
```

You should see a line like:

```
enabled      user     <version>    hermes-autoretry-limit
```

## Step 6 — Run the unit tests (optional but recommended)

```bash
cd hermes-autoretry-limit
uvx pytest tests -q -p no:cacheprovider
```

Every test should pass. GitHub also runs them on Windows, macOS and Linux for
each push to `main` and each pull request. They use a stand-in for Hermes, don't
touch the network and only write to a temp directory.

Optionally, verify against the real Hermes classifier and your live
provider accounts (read-only). These scripts, `tests/dryrun_schedule.py` and
`tests/e2e_failover.py` need the Python that Hermes itself runs on, and say so if
they can't find Hermes. Two known locations:

```bash
# Windows (git-bash)
HERMES_PY="$LOCALAPPDATA/hermes/hermes-agent/venv/Scripts/python.exe"
# macOS desktop app
HERMES_PY="/Applications/Hermes Agent.app/Contents/Resources/agent-payload/venv/bin/python"
```

```bash
"$HERMES_PY" tests/hermes_integration_check.py
# expected: five case lines, a "copilot monthly bench" line, the routes
# from your config.yaml (primary first), then INTEGRATION OK

"$HERMES_PY" tests/probe_usage.py anthropic openai-codex zai
# expected: each provider's usage windows and the blocking reset time

"$HERMES_PY" tests/e2e_failover.py
# expected: one "OK" line per case, then E2E OK. Takes about 4 minutes. Uses throwaway
# Hermes homes and a fake provider; its only download is Hermes's github-copilot plugin
```

## Configure the fallback chain (optional, recommended)

To keep working on another subscription when one runs out, add your backup
providers to Hermes's own `fallback_providers` chain. Run once per provider:

```bash
hermes fallback add
```

The order you add them in is the order Hermes tries them (the primary
`model:` always comes first). Check the result with:

```bash
hermes fallback list
```

The plugin reads this chain; there is no second list to maintain. Try each
provider once in Hermes: the plugin only notices that a fallback doesn't work when
it is needed (see
[`limitations.md`](limitations.md)).

## Step 7 — Start using it

Plugins take effect for sessions started **after** you enable them. Start
a new Hermes session normally:

```bash
hermes
```

Nothing changes about your day-to-day usage. The plugin sits quietly until
you actually hit a genuine usage-limit halt — at which point
it should log something like this to Hermes's log (or wherever your
platform surfaces plugin log output):

```
hermes-autoretry-limit: every provider route exhausted (<provider> halted, <source>); resume of session <id> scheduled at <time> (job <job_id>)
```

or, when a fallback provider can take over:

```
hermes-autoretry-limit: <provider> halted; <provider>/<model> has usage left, Hermes's fallback chain switches to it (no resume scheduled)
```

You also get a desktop notification when a session starts waiting. To see all
waiting sessions at any time:

```bash
hermes autoretry status
```

## Uninstalling

```bash
hermes autoretry cancel --all    # first: a queued job still resumes its session
hermes plugins disable hermes-autoretry-limit
```

The queued jobs retire at their next hourly run. After that you can delete the
plugin directory. If you delete it earlier, the jobs can no longer load the plugin
and print an error every hour, so remove them yourself:

```bash
hermes cron list                    # find the job id/name
hermes cron remove <job_id>
```
