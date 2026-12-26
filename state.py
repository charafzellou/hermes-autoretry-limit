"""On-disk state for hermes-autoretry-limit (self-contained: no sibling imports).

- ``<state_dir>/<session_id>.json``: the one pending scheduled resume of a session.
  Deleted as soon as the session makes progress again (post_api_request hook).
- ``<state_dir>/provider_halts.json``: {canonical provider: {reopens, recorded, request}}.
  Dropped when the reopen epoch passes or a newer call to the provider succeeds.
  Lets a provider with no usage API (Copilot) that just halted count as exhausted.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, Optional

_HALTS_FILE = "provider_halts.json"


def safe_id(session_id: str) -> str:
    return "".join(c for c in str(session_id) if c.isalnum() or c in "-_") or "unknown"


def marker_path(state_dir: Path, session_id: str) -> Path:
    return Path(state_dir) / f"{safe_id(session_id)}.json"


def read_marker(state_dir: Path, session_id: str) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(marker_path(state_dir, session_id).read_text(encoding="utf-8"))
    except Exception:
        return None  # missing/corrupt marker == no pending resume
    return data if isinstance(data, dict) else None


def write_marker(state_dir: Path, session_id: str, data: Dict[str, Any]) -> None:
    Path(state_dir).mkdir(parents=True, exist_ok=True)
    marker_path(state_dir, session_id).write_text(json.dumps(data), encoding="utf-8")


def delete_marker(state_dir: Path, session_id: str) -> bool:
    try:
        marker_path(state_dir, session_id).unlink()
        return True
    except FileNotFoundError:
        return False


def _halt_entries(state_dir: Path, now: float) -> Dict[str, Dict[str, Any]]:
    """Unexpired halts as {provider: {"reopens", "recorded", "request"}}. Entries written
    by older versions are plain reopen epochs: no recording time, no request."""
    try:
        raw = json.loads((Path(state_dir) / _HALTS_FILE).read_text(encoding="utf-8"))
    except Exception:
        return {}
    entries = {}
    for provider, value in (raw.items() if isinstance(raw, dict) else ()):
        entry = value if isinstance(value, dict) else {"reopens": value}
        reopens = entry.get("reopens")
        if isinstance(reopens, (int, float)) and reopens > now:
            entries[str(provider)] = {"reopens": float(reopens), "recorded": entry.get("recorded"),
                                      "request": entry.get("request")}
    return entries


def _write_halts(state_dir: Path, entries: Dict[str, Dict[str, Any]]) -> None:
    Path(state_dir).mkdir(parents=True, exist_ok=True)
    (Path(state_dir) / _HALTS_FILE).write_text(json.dumps(entries), encoding="utf-8")


def provider_halts(state_dir: Path, *, now: Optional[float] = None) -> Dict[str, float]:
    """Recorded halts whose reopen epoch is still in the future."""
    now = time.time() if now is None else now
    return {provider: entry["reopens"] for provider, entry in _halt_entries(state_dir, now).items()}


def record_provider_halt(state_dir: Path, provider: str, reopen_epoch: float, *,
                         now: Optional[float] = None, request_id: Optional[str] = None) -> None:
    now = time.time() if now is None else now
    entries = _halt_entries(state_dir, now)  # also prunes expired entries
    earlier = entries.get(provider, {}).get("reopens", 0.0)
    entries[provider] = {"reopens": max(float(reopen_epoch), earlier), "recorded": now,
                         "request": request_id}
    _write_halts(state_dir, entries)


def clear_provider_halt(state_dir: Path, provider: str, *, started_at: Any = None,
                        request_id: Optional[str] = None, now: Optional[float] = None) -> bool:
    """Forget ``provider``'s halt after a successful call, if that success is newer than the
    halt. It is when the request began after the halt was recorded, or is the very request
    that halted: Hermes retries inside one request (e.g. on another credential) and keeps its
    original start time. Anything else may be an older call finishing late. True if cleared."""
    entries = _halt_entries(state_dir, time.time() if now is None else now)
    entry = entries.get(provider)
    if entry is None:
        return False
    recorded = entry["recorded"]
    newer = (not isinstance(recorded, (int, float))
             or (request_id and request_id == entry["request"])
             or (isinstance(started_at, (int, float)) and started_at > recorded))
    if not newer:
        return False
    del entries[provider]
    _write_halts(state_dir, entries)
    return True
