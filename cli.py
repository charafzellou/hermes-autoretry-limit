"""hermes-autoretry-limit — the ``hermes autoretry`` command (self-contained: no sibling
imports; the plugin passes in its ``state`` module and folder).

``status`` only reads the plugin's files. ``cancel`` only deletes the session's marker. The queued job finds it gone at its next
hourly run and retires. Removing the job here instead would kill a resume in progress.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

_HOUR = 3600
_STATES = {
    "waiting": "waiting for a provider to reopen",
    "checking": "checking every hour for an open provider",
    "resuming": "being resumed now",
    "unscheduled": "not scheduled yet",
}


def setup(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="autoretry_command", required=True, metavar="COMMAND")
    commands.add_parser("status", help="Show waiting sessions and closed providers")
    cancel = commands.add_parser("cancel", help="Don't resume a waiting session automatically")
    target = cancel.add_mutually_exclusive_group(required=True)
    target.add_argument("session", nargs="?", help="Session ID, or the beginning of it")
    target.add_argument("--all", action="store_true", dest="all_sessions",
                        help="Cancel every waiting session")


def run(args: argparse.Namespace, state: Any, state_dir: Path, *, busy_seconds: float,
        max_attempts: int) -> int:
    """Exit code of ``hermes autoretry <command>``."""
    if args.autoretry_command == "status":
        print(format_status(gather_status(state, state_dir, now=time.time(), busy_seconds=busy_seconds),
                            max_attempts=max_attempts))
        return 0
    if args.all_sessions:
        return _cancel_all(state, state_dir, busy_seconds)
    return _cancel_one(args.session, state, state_dir, busy_seconds)


def _cancel(marker: dict, state: Any, state_dir: Path, busy_seconds: float) -> bool:
    session_id = marker["session_id"]
    if not state.delete_marker(state_dir, session_id):
        return False  # resumed or continued a moment ago
    print(f"Cancelled the automatic resume of {session_id}")
    if state.attempt_running(marker, busy_seconds):
        print("  It is being resumed right now. That run is not interrupted, but won't be retried.")
    return True


def _cancel_all(state: Any, state_dir: Path, busy_seconds: float) -> int:
    cancelled = sum(_cancel(marker, state, state_dir, busy_seconds)
                    for marker in state.waiting_markers(state_dir))
    print(f"{cancelled} automatic resume(s) cancelled.")
    return 0


def _cancel_one(wanted: str, state: Any, state_dir: Path, busy_seconds: float) -> int:
    waiting = state.waiting_markers(state_dir)
    matches = [m for m in waiting if m["session_id"] == wanted] or [
        m for m in waiting if wanted and m["session_id"].startswith(wanted)]
    if len(matches) > 1:
        print(f"{len(matches)} waiting sessions begin with {wanted!r}. Nothing was cancelled:",
              file=sys.stderr)
        for marker in matches:
            print(f"  {marker['session_id']}", file=sys.stderr)
        return 1
    if not matches or not _cancel(matches[0], state, state_dir, busy_seconds):
        print(f"No session waiting to resume matches {wanted!r}.", file=sys.stderr)
        return 1
    return 0


def _epoch(value: Any) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except ValueError:
        return None


def _session_status(marker: Dict[str, Any], running: bool, failed: List, now: float) -> Dict[str, Any]:
    first_check = _epoch(marker.get("fire_at"))
    next_check = first_check
    if first_check is not None and first_check <= now:
        # The job repeats at this minute of every hour. One-shot jobs of older versions
        # (no name) don't repeat.
        next_check = (first_check + (int((now - first_check) // _HOUR) + 1) * _HOUR
                      if marker.get("job_name") else None)
    return {
        "session_id": marker["session_id"], "provider": marker.get("provider") or "unknown provider",
        "halted_at": _epoch(marker.get("scheduled_at")), "next_check": next_check,
        "attempts": marker.get("attempts") or 0,
        "failed_fallbacks": [f"{provider}/{model}" for provider, model in failed],
        "scheduler_missing": bool(marker.get("scheduler_missing")),
        "state": "unscheduled" if marker.get("unscheduled") else "resuming" if running else
                 "waiting" if first_check is not None and first_check > now else "checking",
    }


def gather_status(state: Any, state_dir: Path, *, now: float, busy_seconds: float) -> Dict[str, List]:
    """Everything ``status`` shows, as epochs. Reads files only: no lock, no network."""
    sessions = [_session_status(m, state.attempt_running(m, busy_seconds, now=now), state.skipped_routes(m), now)
                for m in state.waiting_markers(state_dir)]
    sessions.sort(key=lambda s: (s["next_check"] is None, s["next_check"] or 0, s["session_id"]))
    halts = state.provider_halts(state_dir, now=now)
    return {"sessions": sessions, "closed": sorted(halts.items(), key=lambda item: item[1])}


def _local(epoch: Optional[float]) -> str:
    return "unknown" if epoch is None else datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M")


def format_status(status: Dict[str, List], *, max_attempts: int) -> str:
    lines = [f"Sessions waiting to resume: {len(status['sessions'])}"]
    for s in status["sessions"]:
        lines += ["", f"  {s['session_id']}",
                  f"    State:       {_STATES[s['state']]}",
                  f"    Halted:      {_local(s['halted_at'])} ({s['provider']})",
                  f"    Next check:  {_local(s['next_check'])}",
                  f"    Attempts:    {s['attempts']} of {max_attempts}"]
        if s["failed_fallbacks"]:
            lines.append(f"    Not used:    {', '.join(s['failed_fallbacks'])} (did not work when the session stopped)")
        if s["state"] == "unscheduled":
            lines += ["    Problem:     its cron job could not be created. The plugin tries again every",
                      "                 5 minutes while Hermes runs. To resume it yourself now:",
                      f"                 hermes --resume {s['session_id']}"]
        elif s["scheduler_missing"]:
            lines += ["    Problem:     Hermes's scheduler was not running when this was scheduled.",
                      "                 Check it with: hermes cron status"]
    lines += ["", "Providers counted as closed:" if status["closed"] else "Providers counted as closed: none"]
    lines += [f"  {provider:<14} until {_local(epoch)}" for provider, epoch in status["closed"]]
    if status["sessions"]:
        lines += ["", "Checks only run while Hermes's scheduler does (see: hermes cron status, hermes cron list).",
                  "To cancel one: hermes autoretry cancel <session id>"]
    return "\n".join(lines)
