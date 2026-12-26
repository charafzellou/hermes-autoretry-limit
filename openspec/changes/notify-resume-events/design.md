# Design

## Context

Events happen in two places: in a Hermes process when a session halts, and in the cron job later. `hermes send` works without a running gateway for some platforms but fails if none is set up, as on the development Mac.

## Goals / Non-Goals

**Goals:** you learn about a stopped session without looking for it, with no setup.

**Non-Goals:** guaranteed delivery.

## Decisions

**Desktop by default.** It needs no account and stays on the computer. Messaging was rejected as the default, because it needs setup and sends data outside.

**Text is passed as data, never as code.** Session IDs and provider names go to `osascript` and `notify-send` as arguments, and to PowerShell through environment variables.

**Sent in the background from hooks, directly from the cron job.** The job may end right after sending, so it waits for the result.

**Cron delivery was not used** (`hermes cron create --deliver`): it would also send the output of every hourly check.

## Risks / Trade-offs

- [The system may block notifications from background programs, or a gateway running as a service may have no desktop] → The user checks it on a real computer in the last task. The saved job output stays as it is.
- [Several sessions halt together and send several notifications] → One per session, once.
- [Windows and Linux notifications cannot be seen from the development Mac] → Commands are covered by unit tests. A real check on Windows is part of the last task.

## Verification

- On macOS, a real halt in a throwaway Hermes home led to a notification. The system log shows that it was displayed and then dismissed by the user. macOS lists it under Script Editor.
- `hermes send --quiet` also hides the reason for a failure, so the plugin does not use it.
- On Windows, a unit test builds the notification with the real PowerShell but does not show it. It runs on GitHub.
- Not run: a visible notification on Windows or Linux, and a real messaging platform.
