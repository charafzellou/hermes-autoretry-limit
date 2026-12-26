"""On-disk state for hermes-autoretry-limit (self-contained: no sibling imports).

- ``<state_dir>/<session_id>.json``: the one pending scheduled resume of a session.
  Deleted as soon as the session makes progress again (post_api_request hook).
- ``<state_dir>/provider_halts.json``: {canonical provider: {reopens, recorded, request}}.
  Dropped when the reopen epoch passes or a newer call to the provider succeeds.
  Lets a provider with no usage API (Copilot) that just halted count as exhausted.
- ``<state_dir>/.lock``: held while one process changes any of these files.

Hermes sessions and resume jobs are separate processes that share these files. Files are
replaced in one step, so reads need no lock; every change is a read and a write under it.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Optional

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

logger = logging.getLogger("plugin.claude_usage_autoresume")

_HALTS_FILE = "provider_halts.json"
_LOCK_FILE = ".lock"
# Longest wait for another process. After it the change is made anyway: losing an update
# is a smaller problem than holding up a Hermes turn.
_LOCK_WAIT_SECONDS = 2.0
# Windows refuses to open, replace or delete a file while another process is using it.
# That lasts milliseconds; elsewhere a permission error is real and not worth a retry.
_SHARING_RETRY_SECONDS = 0.5 if os.name == "nt" else 0.0


def _retry_sharing(action: Callable[[], Any]) -> Any:
    deadline = time.monotonic() + _SHARING_RETRY_SECONDS
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def _try_lock(handle: Any) -> bool:
    """The system releases this lock when the process ends, however it ends."""
    try:
        if fcntl:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


def _unlock(handle: Any) -> None:
    if fcntl:
        fcntl.flock(handle, fcntl.LOCK_UN)
    else:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


@contextlib.contextmanager
def _locked(state_dir: Path) -> Iterator[None]:
    """One change at a time across processes and threads. Not reentrant."""
    Path(state_dir).mkdir(parents=True, exist_ok=True)
    with open(Path(state_dir) / _LOCK_FILE, "a+b") as handle:
        deadline = time.monotonic() + _LOCK_WAIT_SECONDS
        locked = _try_lock(handle)
        while not locked and time.monotonic() < deadline:
            time.sleep(0.01)
            locked = _try_lock(handle)
        if not locked:
            logger.warning("hermes-autoretry-limit: state files still locked after %.0f s; "
                           "writing without the lock", _LOCK_WAIT_SECONDS)
        try:
            yield
        finally:
            if locked:
                _unlock(handle)


def _read_json(path: Path) -> Any:
    """Parsed content, or None if the file is missing or corrupt."""
    try:
        return json.loads(_retry_sharing(lambda: path.read_text(encoding="utf-8")))
    except Exception:
        return None


def _write_json(path: Path, data: Any) -> None:
    """Replace ``path`` in one step. The temporary name does not end in .json, so it is
    never taken for a marker."""
    temporary = path.with_name(f".{path.name}.{os.getpid()}-{secrets.token_hex(4)}.tmp")
    try:
        temporary.write_text(json.dumps(data), encoding="utf-8")
        _retry_sharing(lambda: os.replace(temporary, path))
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise


def safe_id(session_id: str) -> str:
    return "".join(c for c in str(session_id) if c.isalnum() or c in "-_") or "unknown"


def marker_path(state_dir: Path, session_id: str) -> Path:
    return Path(state_dir) / f"{safe_id(session_id)}.json"


def read_marker(state_dir: Path, session_id: str) -> Optional[Dict[str, Any]]:
    data = _read_json(marker_path(state_dir, session_id))
    return data if isinstance(data, dict) else None  # missing/corrupt == no pending resume


def write_marker(state_dir: Path, session_id: str, data: Dict[str, Any]) -> None:
    """Store a new marker, taking over from any earlier job's. To change an existing one,
    use :func:`update_marker`."""
    with _locked(state_dir):
        _write_json(marker_path(state_dir, session_id), data)


def update_marker(state_dir: Path, session_id: str, job_name: Optional[str],
                  changes: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Apply ``changes`` (None removes a key) if the marker still belongs to ``job_name``.
    Returns the new marker, or None if it was deleted or taken over in the meantime: it
    then stays as it is, because the session has moved on."""
    with _locked(state_dir):
        marker = read_marker(state_dir, session_id)
        if marker is None or marker.get("job_name") != job_name:
            return None
        marker = {k: v for k, v in {**marker, **changes}.items() if k not in changes or v is not None}
        _write_json(marker_path(state_dir, session_id), marker)
        return marker


_ANY_JOB = object()


def delete_marker(state_dir: Path, session_id: str, *, job_name: Any = _ANY_JOB) -> bool:
    """True if a marker was deleted. With ``job_name``, only if it belongs to that job."""
    path = marker_path(state_dir, session_id)
    if not path.exists():
        return False  # the usual case after a successful call: no lock needed
    with _locked(state_dir):
        if job_name is not _ANY_JOB and (read_marker(state_dir, session_id) or {}).get("job_name") != job_name:
            return False
        try:
            _retry_sharing(path.unlink)
            return True
        except FileNotFoundError:
            return False


def _halt_entries(state_dir: Path, now: float) -> Dict[str, Dict[str, Any]]:
    """Unexpired halts as {provider: {"reopens", "recorded", "request"}}. Entries written
    by older versions are plain reopen epochs: no recording time, no request."""
    raw = _read_json(Path(state_dir) / _HALTS_FILE)
    entries = {}
    for provider, value in (raw.items() if isinstance(raw, dict) else ()):
        entry = value if isinstance(value, dict) else {"reopens": value}
        reopens = entry.get("reopens")
        if isinstance(reopens, (int, float)) and reopens > now:
            entries[str(provider)] = {"reopens": float(reopens), "recorded": entry.get("recorded"),
                                      "request": entry.get("request")}
    return entries


def provider_halts(state_dir: Path, *, now: Optional[float] = None) -> Dict[str, float]:
    """Recorded halts whose reopen epoch is still in the future."""
    now = time.time() if now is None else now
    return {provider: entry["reopens"] for provider, entry in _halt_entries(state_dir, now).items()}


def record_provider_halt(state_dir: Path, provider: str, reopen_epoch: float, *,
                         now: Optional[float] = None, request_id: Optional[str] = None) -> None:
    now = time.time() if now is None else now
    with _locked(state_dir):
        entries = _halt_entries(state_dir, now)  # also prunes expired entries
        earlier = entries.get(provider, {}).get("reopens", 0.0)
        entries[provider] = {"reopens": max(float(reopen_epoch), earlier), "recorded": now,
                             "request": request_id}
        _write_json(Path(state_dir) / _HALTS_FILE, entries)


def clear_provider_halt(state_dir: Path, provider: str, *, started_at: Any = None,
                        request_id: Optional[str] = None, now: Optional[float] = None) -> bool:
    """Forget ``provider``'s halt after a successful call, if that success is newer than the
    halt. It is when the request began after the halt was recorded, or is the very request
    that halted: Hermes retries inside one request (e.g. on another credential) and keeps its
    original start time. Anything else may be an older call finishing late. True if cleared."""
    now = time.time() if now is None else now

    def outdated(entry: Optional[Dict[str, Any]]) -> bool:
        if entry is None:
            return False
        recorded = entry["recorded"]
        return bool(not isinstance(recorded, (int, float))
                    or (request_id and request_id == entry["request"])
                    or (isinstance(started_at, (int, float)) and started_at > recorded))

    if not outdated(_halt_entries(state_dir, now).get(provider)):
        return False  # the usual case after a successful call: no lock needed
    with _locked(state_dir):
        entries = _halt_entries(state_dir, now)
        if not outdated(entries.get(provider)):
            return False  # it halted again just now
        del entries[provider]
        _write_json(Path(state_dir) / _HALTS_FILE, entries)
        return True
