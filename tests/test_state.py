import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from autoresume_plugin import state

NOW = 1_800_000_000.0


def test_marker_roundtrip_and_delete(tmp_path):
    assert state.read_marker(tmp_path, "s1") is None
    state.write_marker(tmp_path / "sub", "s1", {"mode": "wait"})
    assert state.read_marker(tmp_path / "sub", "s1") == {"mode": "wait"}
    assert state.delete_marker(tmp_path / "sub", "s1") is True
    assert state.delete_marker(tmp_path / "sub", "s1") is False


def test_corrupt_marker_reads_as_none(tmp_path):
    state.marker_path(tmp_path, "s1").write_text("{nope", encoding="utf-8")
    assert state.read_marker(tmp_path, "s1") is None


def test_marker_path_strips_unsafe_chars(tmp_path):
    assert state.marker_path(tmp_path, "../a b").name == "ab.json"
    assert state.marker_path(tmp_path, "///").name == "unknown.json"


def test_provider_halts_keep_latest_and_drop_expired(tmp_path):
    state.record_provider_halt(tmp_path, "copilot", NOW + 100, now=NOW)
    state.record_provider_halt(tmp_path, "copilot", NOW + 50, now=NOW)   # earlier: ignored
    state.record_provider_halt(tmp_path, "zai", NOW + 10, now=NOW)
    assert state.provider_halts(tmp_path, now=NOW) == {"copilot": NOW + 100, "zai": NOW + 10}
    assert state.provider_halts(tmp_path, now=NOW + 20) == {"copilot": NOW + 100}


def test_provider_halts_missing_or_corrupt_file(tmp_path):
    assert state.provider_halts(tmp_path, now=NOW) == {}
    (tmp_path / "provider_halts.json").write_text("[1,2]", encoding="utf-8")
    assert state.provider_halts(tmp_path, now=NOW) == {}


def _clear(tmp_path, provider="zai", **kw):
    return state.clear_provider_halt(tmp_path, provider, now=NOW + 5, **kw)


def test_newer_call_clears_only_its_own_provider(tmp_path):
    state.record_provider_halt(tmp_path, "zai", NOW + 100, now=NOW)
    state.record_provider_halt(tmp_path, "copilot", NOW + 100, now=NOW)
    assert _clear(tmp_path, started_at=NOW + 1) is True
    assert state.provider_halts(tmp_path, now=NOW) == {"copilot": NOW + 100}


def test_older_or_undated_call_keeps_the_halt_and_writes_nothing(tmp_path):
    state.record_provider_halt(tmp_path, "zai", NOW + 100, now=NOW, request_id="r1")
    path = tmp_path / "provider_halts.json"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")  # a rewrite would drop this
    before = path.read_text(encoding="utf-8")
    assert _clear(tmp_path, started_at=NOW - 1, request_id="r0") is False
    assert _clear(tmp_path) is False
    assert _clear(tmp_path, provider="copilot", started_at=NOW + 1) is False
    assert path.read_text(encoding="utf-8") == before


def test_retry_inside_the_halted_request_clears(tmp_path):
    state.record_provider_halt(tmp_path, "zai", NOW + 100, now=NOW, request_id="r1")
    assert _clear(tmp_path, started_at=NOW - 1, request_id="r1") is True


def test_repeated_halt_moves_the_recording_time(tmp_path):
    state.record_provider_halt(tmp_path, "zai", NOW + 100, now=NOW, request_id="r1")
    state.record_provider_halt(tmp_path, "zai", NOW + 50, now=NOW + 3, request_id="r2")
    assert _clear(tmp_path, started_at=NOW + 1, request_id="r1") is False  # older than the second halt
    assert state.provider_halts(tmp_path, now=NOW) == {"zai": NOW + 100}


def test_entries_from_older_versions(tmp_path):
    path = tmp_path / "provider_halts.json"
    path.write_text('{"zai": %f, "copilot": %f, "x": {"reopens": "soon"}, "y": null}' % (NOW + 100, NOW - 1),
                    encoding="utf-8")
    assert state.provider_halts(tmp_path, now=NOW) == {"zai": NOW + 100}
    assert _clear(tmp_path) is True
    assert state.provider_halts(tmp_path, now=NOW) == {}


# --- several processes at once ------------------------------------------------------

STATE_PY = Path(state.__file__)
LOAD_STATE = f"""
import importlib.util, sys, time
from pathlib import Path
spec = importlib.util.spec_from_file_location("state", {str(STATE_PY)!r})
state = importlib.util.module_from_spec(spec); spec.loader.exec_module(state)
folder = Path(sys.argv[1])
"""


def _python(code, *args):
    return subprocess.Popen([sys.executable, "-c", LOAD_STATE + code, *map(str, args)],
                            stdout=subprocess.PIPE, text=True)


def _leftovers(folder):
    return [p.name for p in folder.iterdir() if p.name.endswith(".tmp")]


def test_parallel_processes_lose_no_halt_and_readers_see_whole_files(tmp_path):
    writers = [_python("""
state._LOCK_WAIT_SECONDS = 60  # a slow test machine must not turn into a lost update
for i in range(20):
    state.record_provider_halt(folder, f"p{sys.argv[2]}-{i}", time.time() + 3600)
""", tmp_path, n) for n in range(6)]
    path, reads = tmp_path / "provider_halts.json", 0
    while any(w.poll() is None for w in writers):
        if path.exists():
            json.loads(state._retry_sharing(lambda: path.read_text(encoding="utf-8")))  # never partial
            reads += 1
    assert [w.wait() for w in writers] == [0] * 6 and reads
    assert len(state.provider_halts(tmp_path)) == 120 and _leftovers(tmp_path) == []


def test_lock_of_a_killed_process_is_released(tmp_path, caplog):
    holder = _python("""
with state._locked(folder):
    print("locked", flush=True); time.sleep(60)
""", tmp_path)
    assert holder.stdout.readline().strip() == "locked"
    holder.kill()
    holder.wait()
    state.write_marker(tmp_path, "s1", {"a": 1})
    assert state.read_marker(tmp_path, "s1") == {"a": 1} and not caplog.records


def test_long_held_lock_delays_but_never_blocks(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(state, "_LOCK_WAIT_SECONDS", 0.2)
    with state._locked(tmp_path):
        began = time.monotonic()
        state.write_marker(tmp_path, "s1", {"a": 1})  # same process, other handle: still excluded
        assert 0.2 <= time.monotonic() - began < 2
    assert state.read_marker(tmp_path, "s1") == {"a": 1}
    assert "still locked" in caplog.text


def test_waiting_change_goes_ahead_once_the_lock_is_free(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(state, "_LOCK_WAIT_SECONDS", 30)
    thread = threading.Thread(target=state.write_marker, args=(tmp_path, "s1", {"a": 1}))
    with state._locked(tmp_path):
        thread.start()
        time.sleep(0.1)
        assert state.read_marker(tmp_path, "s1") is None
    thread.join(10)
    assert state.read_marker(tmp_path, "s1") == {"a": 1} and not caplog.records


def test_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    state.write_marker(tmp_path, "s1", {"a": 1})

    def broken(*_args):
        raise OSError("disk")

    monkeypatch.setattr(state.os, "replace", broken)
    with pytest.raises(OSError):
        state.write_marker(tmp_path, "s1", {"a": 2})
    assert state.read_marker(tmp_path, "s1") == {"a": 1} and _leftovers(tmp_path) == []


def test_file_in_use_on_windows_is_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "_SHARING_RETRY_SECONDS", 5)
    real, refusals = os.replace, [PermissionError(), PermissionError()]

    def busy_twice(*args):
        if refusals:
            raise refusals.pop()
        real(*args)

    monkeypatch.setattr(state.os, "replace", busy_twice)
    state.write_marker(tmp_path, "s1", {"a": 1})
    assert state.read_marker(tmp_path, "s1") == {"a": 1} and refusals == []


def test_only_markers_look_like_markers(tmp_path):
    state.write_marker(tmp_path, "s1", {})
    state.record_provider_halt(tmp_path, "zai", NOW + 100, now=NOW)
    assert {p.name for p in tmp_path.glob("*.json")} == {"s1.json", "provider_halts.json"}


# --- markers belong to one job --------------------------------------------------------


def test_update_marker_changes_and_removes_keys(tmp_path):
    state.write_marker(tmp_path, "s1", {"job_name": "j1", "keep": None, "old": 1})
    updated = state.update_marker(tmp_path, "s1", "j1", {"new": 2, "old": None})
    assert updated == state.read_marker(tmp_path, "s1") == {"job_name": "j1", "keep": None, "new": 2}


def test_update_marker_leaves_deleted_and_taken_over_markers_alone(tmp_path):
    assert state.update_marker(tmp_path, "s1", "j1", {"a": 1}) is None
    assert state.read_marker(tmp_path, "s1") is None
    state.write_marker(tmp_path, "s1", {"job_name": "j2"})
    assert state.update_marker(tmp_path, "s1", "j1", {"a": 1}) is None
    assert state.update_marker(tmp_path, "s1", None, {"a": 1}) is None  # an old one-shot job
    assert state.read_marker(tmp_path, "s1") == {"job_name": "j2"}


def test_delete_marker_of_another_job_is_refused(tmp_path):
    state.write_marker(tmp_path, "s1", {"job_name": "j2"})
    assert state.delete_marker(tmp_path, "s1", job_name="j1") is False
    assert state.delete_marker(tmp_path, "s1", job_name="j2") is True
