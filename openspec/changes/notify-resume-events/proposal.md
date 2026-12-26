# Proposal

## Why

The plugin works while you are away, but only writes to logs and saved job output. A session that has stopped for good is easy to miss.

## What Changes

- The plugin sends a short notification when a session starts waiting, when its resume has finished, and when it will not be resumed automatically.
- By default it is a desktop notification on Windows, macOS or Linux.
- The new setting `notify` can send it to a messaging platform set up in Hermes instead, or turn it off.

Out of scope: a message for each hourly check or each failed attempt, buttons in the notification, and email.

## Capabilities

### New Capabilities

- `resume-notifications`: which events are announced, where and with what content.

### Modified Capabilities

None.

## Impact

- Code: a new `notify.py`, calls from `__init__.py`, and their tests.
- System: uses `osascript` on macOS, PowerShell on Windows and `notify-send` on Linux. No new Python dependency.
- Hermes: uses `hermes send` when a messaging platform is chosen.
- Docs: `README.md`, `docs/architecture.md`, `docs/limitations.md` and `docs/faq-and-troubleshooting.md`.
- Needs `cancel-and-expire-resumes` and `recover-failed-scheduling`, whose outcomes it announces.
