# Design

## Context

Markers already store the halt time as `scheduled_at`, and a job without a marker already retires. A probe confirmed that a plugin can add `hermes autoretry ...` with its own subcommands, and that `hermes config set plugins.entries.hermes-autoretry-limit.settings.max_wait_hours 24` stores a value.

## Goals / Non-Goals

**Goals:** an easy way to say "not this one", and an upper limit for forgotten sessions.

**Non-Goals:** guessing whether the user still cares about a session.

## Decisions

**Cancelling deletes the marker.** This reuses the existing path: the job retires at its next hourly run. Removing the job at once was rejected, because `hermes cron remove` would also kill a resume that is running.

**The wait is counted from the latest halt.** A session that resumes, makes progress and halts again is being worked on, so its clock restarts.

**31 days by default.** Resets can be a month away: Copilot reopens on the 1st, up to 31 days after a halt, and a Codex window with a reset 30 days ahead was seen on a real account. A shorter default would silently break those resumes.

**2 hours of tolerance before a waiting resume expires.** The first check comes shortly after the reset, so without it a wait of exactly 31 days would expire at the moment it could resume.

**The plugin reads the setting on each use,** through the configuration loader it already uses for routes. This works in the cron job, where the plugin is not registered with Hermes.

**Commands live in `cli.py`,** so that `__init__.py` does not grow further. `add-status-command` extends the same file.

## Risks / Trade-offs

- [An abandoned session still resumes within the 31 days] → Use the cancel command, or lower the setting.
- [A lowered maximum also stops long waits the user did want] → The log message gives the setting and the manual command.
