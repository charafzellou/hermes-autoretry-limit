"""On-disk state for hermes-autoretry-limit (self-contained: no sibling imports).

- ``<state_dir>/<session_id>.json``: the one pending scheduled resume of a session.
  Deleted as soon as the session makes progress again (post_api_request hook).
- ``<state_dir>/provider_halts.json``: {canonical provider: epoch its window reopens}.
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


def provider_halts(state_dir: Path, *, now: Optional[float] = None) -> Dict[str, float]:
    """Recorded halts whose reopen epoch is still in the future."""
    now = time.time() if now is None else now
    try:
        raw = json.loads((Path(state_dir) / _HALTS_FILE).read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): float(v) for k, v in raw.items()
            if isinstance(v, (int, float)) and float(v) > now}


def record_provider_halt(state_dir: Path, provider: str, reopen_epoch: float, *,
                         now: Optional[float] = None) -> None:
    halts = provider_halts(state_dir, now=now)  # also prunes expired entries
    halts[provider] = max(float(reopen_epoch), halts.get(provider, 0.0))
    Path(state_dir).mkdir(parents=True, exist_ok=True)
    (Path(state_dir) / _HALTS_FILE).write_text(json.dumps(halts), encoding="utf-8")
