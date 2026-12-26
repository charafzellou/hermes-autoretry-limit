import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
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


# --- sessions without a job -----------------------------------------------------------


def test_only_one_process_claims_an_unscheduled_session(tmp_path):
    state.write_marker(tmp_path, "s1", {"session_id": "s1", "unscheduled": True, "tried_at": 1.0})
    claims = [_python("""
state._LOCK_WAIT_SECONDS = 60
print(bool(state.claim_unscheduled(folder, "s1", now=time.time(), retry_seconds=300)))
""", tmp_path) for _ in range(6)]
    assert sorted(c.communicate()[0].strip() for c in claims) == ["False"] * 5 + ["True"]


@pytest.mark.parametrize("marker, due", [
    (None, False), ({"job_name": "j"}, False), ({"unscheduled": True}, True),
    ({"unscheduled": True, "tried_at": NOW - 299}, False), ({"unscheduled": True, "tried_at": NOW - 300}, True)])
def test_claim_only_when_due(tmp_path, marker, due):
    if marker is not None:
        state.write_marker(tmp_path, "s1", marker)
    claim = state.claim_unscheduled(tmp_path, "s1", now=NOW, retry_seconds=300)
    assert claim == ({**marker, "tried_at": NOW} if due else None)
    assert state.read_marker(tmp_path, "s1") == (claim if due else marker)


def test_conditional_write(tmp_path):
    assert state.write_marker(tmp_path, "s1", {"a": 1}, only_if=lambda current: current is None) is True
    assert state.write_marker(tmp_path, "s1", {"a": 2}, only_if=lambda current: current is None) is False
    assert state.read_marker(tmp_path, "s1") == {"a": 1}


# --- a minute of the hour for each job --------------------------------------------------


def _at(clock, day=1):
    return datetime.fromisoformat(f"2026-12-{day:02}T{clock}:00+00:00")


def _reserve(folder, sid, clock, now=NOW, **kwargs):
    return state.reserve_slot(folder, sid, _at(clock), gap_minutes=5, now=now, **kwargs).strftime("%H:%M")


def _job(folder, sid, clock, day=1, **extra):
    state.write_marker(folder, sid, {"session_id": sid, "job_name": f"job-{sid}",
                                     "fire_at": _at(clock, day).isoformat(), **extra})


def test_slot_is_the_earliest_run_when_nobody_is_near(tmp_path):
    _job(tmp_path, "a", "02:06")
    _job(tmp_path, "b", "09:56")
    assert _reserve(tmp_path, "s", "03:01") == "03:01"


@pytest.mark.parametrize("other, day, expected", [
    ("03:59", 1, "04:08"),  # across the hour: 03:58 and 04:03 are too close to :59
    ("17:59", 9, "04:08"),  # another hour and day: both check every hour, so they still meet
    ("03:53", 1, "03:58"), ("03:54", 1, "04:03"), ("04:02", 1, "04:08"), ("04:03", 1, "03:58")])
def test_slot_keeps_its_distance_on_the_clock_face(tmp_path, other, day, expected):
    _job(tmp_path, "a", other, day)
    assert _reserve(tmp_path, "s", "03:58") == expected


def test_slots_in_other_time_zones(tmp_path):
    state.write_marker(tmp_path, "a", {"session_id": "a", "job_name": "j", "fire_at": "2026-12-01T08:31:00+05:30"})
    assert _reserve(tmp_path, "s", "03:01") == "03:06"  # 08:31 there is 03:01 UTC


def test_twelve_slots_then_the_earliest(tmp_path):
    slots = [_reserve(tmp_path, f"s{n}", "03:01") for n in range(12)]
    assert slots == [f"{3 + (1 + 5 * n) // 60:02}:{(1 + 5 * n) % 60:02}" for n in range(12)]
    assert _reserve(tmp_path, "s12", "03:01") == "03:01"


def test_own_slot_and_sessions_without_a_job_do_not_count(tmp_path):
    _job(tmp_path, "s", "02:01")  # scheduled again after another halt
    _job(tmp_path, "done", "02:01", resumed_at="2026-01-01T00:00:00+00:00")
    _job(tmp_path, "odd", "02:01", fire_at="garbage")
    state.write_marker(tmp_path, "none", {"session_id": "none", "unscheduled": True, "fire_at": _at("02:01").isoformat()})
    assert _reserve(tmp_path, "s", "03:01") == "03:01" == _reserve(tmp_path, "s", "03:01")


def test_reservation_lapses_unless_a_marker_follows(tmp_path):
    assert _reserve(tmp_path, "a", "03:01") == "03:01"
    assert _reserve(tmp_path, "b", "03:01", now=NOW + 119) == "03:06"
    assert _reserve(tmp_path, "c", "03:01", now=NOW + 121) == "03:01"
    assert state.waiting_markers(tmp_path) == []  # the file is not mistaken for a marker


def test_corrupt_slots_file_is_ignored(tmp_path):
    for content in ("{", "[]", '{"a": 1, "b": {"reserved": "x"}, "c": {"reserved": 1e99, "fire_at": 5}}'):
        (tmp_path / ".slots").write_text(content, encoding="utf-8")
        assert _reserve(tmp_path, "s", "03:01") == "03:01"


def test_parallel_processes_get_different_slots(tmp_path):
    workers = [_python("""
from datetime import datetime
state._LOCK_WAIT_SECONDS = 60
print(state.reserve_slot(folder, sys.argv[2], datetime.fromisoformat("2026-12-01T03:01:00+00:00"), gap_minutes=5).minute)
""", tmp_path, f"s{n}") for n in range(8)]
    assert sorted(int(w.communicate()[0]) for w in workers) == [1 + 5 * n for n in range(8)]


# --- retired jobs ---------------------------------------------------------------------

DAY = 24 * 3600


def _removable(folder, **kwargs):
    return state.removable_jobs(folder, **{"min_age": 7 * DAY, "limit": 10, "now": NOW, **kwargs})


def test_jobs_are_removable_a_week_after_retiring(tmp_path):
    for name, days in (("new", 1), ("week", 7), ("older", 8), ("almost", 6.99)):
        state.record_retired(tmp_path, name, now=NOW - days * DAY)
    assert _removable(tmp_path) == ["older", "week"]
    state.forget_retired(tmp_path, "older")
    state.forget_retired(tmp_path, "unknown")
    assert _removable(tmp_path) == ["week"]
    assert state.waiting_markers(tmp_path) == []


def test_a_job_named_by_a_marker_is_never_removable(tmp_path):
    state.record_retired(tmp_path, "j1", now=NOW - 8 * DAY)
    state.write_marker(tmp_path, "s1", {"session_id": "s1", "job_name": "j1"})
    assert _removable(tmp_path) == []
    state.delete_marker(tmp_path, "s1")
    assert _removable(tmp_path) == ["j1"]


def test_removals_are_limited_oldest_first(tmp_path):
    for n in range(25):
        state.record_retired(tmp_path, f"j{n:02}", now=NOW - (30 - n) * DAY)
    first = _removable(tmp_path)
    assert first == [f"j{n:02}" for n in range(10)]
    for name in first:
        state.forget_retired(tmp_path, name)
    assert _removable(tmp_path)[0] == "j10"


@pytest.mark.parametrize("content", ["{", "[]", '{"j": "yesterday", "k": null}'])
def test_corrupt_record_removes_nothing(tmp_path, content):
    (tmp_path / ".retired").write_text(content, encoding="utf-8")
    assert _removable(tmp_path) == []
    state.record_retired(tmp_path, "j1", now=NOW - 8 * DAY)
    assert _removable(tmp_path) == ["j1"]
