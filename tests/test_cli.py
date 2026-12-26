"""`hermes autoretry`, driven through the parser and handler the plugin registers."""
import argparse
from datetime import datetime, timedelta, timezone

import pytest

import autoresume_plugin as plugin
from autoresume_plugin import state


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin, "_STATE_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def autoretry(folder):
    """Run `hermes autoretry <args>`; returns the exit code."""
    registered = {}

    class Ctx:
        def register_hook(self, *_args):
            pass

        def register_cli_command(self, **kwargs):
            registered.update(kwargs)

    plugin.register(Ctx())
    parser = argparse.ArgumentParser()
    registered["setup_fn"](parser)
    return lambda *argv: registered["handler_fn"](parser.parse_args(argv))


def _wait(folder, *session_ids, **extra):
    for sid in session_ids:
        state.write_marker(folder, sid, {"session_id": sid, "job_name": f"job-{sid}", **extra})


def _waiting(folder):
    return sorted(m["session_id"] for m in state.waiting_markers(folder))


def test_cancel_by_full_id_and_by_beginning(folder, autoretry, capsys):
    _wait(folder, "abc-1", "xyz-2", "xyz-22")
    assert autoretry("cancel", "ab") == 0
    assert "abc-1" in capsys.readouterr().out and _waiting(folder) == ["xyz-2", "xyz-22"]
    assert autoretry("cancel", "xyz-2") == 0  # a full ID wins over a longer one that begins with it
    assert _waiting(folder) == ["xyz-22"]


def test_cancel_ambiguous_changes_nothing(folder, autoretry, capsys):
    _wait(folder, "abc-1", "abc-2")
    assert autoretry("cancel", "abc") == 1
    err = capsys.readouterr().err
    assert "abc-1" in err and "abc-2" in err and _waiting(folder) == ["abc-1", "abc-2"]


@pytest.mark.parametrize("wanted", ["nope", "", "*", "../abc-1", "provider_halts"])
def test_cancel_without_a_match_fails(folder, autoretry, capsys, wanted):
    _wait(folder, "abc-1")
    state.record_provider_halt(folder, "zai", 9e9)
    assert autoretry("cancel", wanted) == 1
    assert "No session waiting" in capsys.readouterr().err
    assert _waiting(folder) == ["abc-1"] and state.provider_halts(folder)


def test_cancel_when_nothing_was_ever_stored(folder, autoretry, monkeypatch):
    monkeypatch.setattr(plugin, "_STATE_DIR", folder / "missing")
    assert autoretry("cancel", "abc") == 1 and autoretry("cancel", "--all") == 0


def test_cancel_all_keeps_halt_records_and_reports_the_count(folder, autoretry, capsys):
    _wait(folder, "a", "b", "c")
    (folder / "broken.json").write_text("{", encoding="utf-8")
    state.record_provider_halt(folder, "zai", 9e9)
    assert autoretry("cancel", "--all") == 0
    assert "3 automatic resume(s) cancelled" in capsys.readouterr().out
    assert _waiting(folder) == [] and "zai" in state.provider_halts(folder)
    assert autoretry("cancel", "--all") == 0
    assert "0 automatic resume(s) cancelled" in capsys.readouterr().out


@pytest.mark.parametrize("minutes_ago, running", [(5, True), (120, False)])
def test_cancel_says_when_the_resume_is_running(folder, autoretry, capsys, minutes_ago, running):
    started = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    _wait(folder, "abc", attempts=1, attempt_started_at=started.isoformat())
    assert autoretry("cancel", "abc") == 0
    assert ("being resumed right now" in capsys.readouterr().out) is running
    assert _waiting(folder) == []


def test_already_resumed_one_shot_is_not_waiting(folder, autoretry):
    _wait(folder, "abc", resumed_at="2026-01-01T00:00:00+00:00")
    assert autoretry("cancel", "abc") == 1


@pytest.mark.parametrize("argv", [[], ["cancel"], ["cancel", "abc", "--all"]])
def test_incomplete_commands_are_usage_errors(autoretry, argv):
    with pytest.raises(SystemExit) as error:
        autoretry(*argv)
    assert error.value.code == 2


# --- status ---------------------------------------------------------------------------

NOW = datetime(2026, 12, 26, 15, 30, tzinfo=timezone.utc).timestamp()


def _iso(minutes_from_now):
    return datetime.fromtimestamp(NOW + minutes_from_now * 60, tz=timezone.utc).isoformat()


def _status(folder):
    return plugin.cli.gather_status(state, folder, now=NOW, busy_seconds=plugin._ATTEMPT_BUSY_SECONDS)


def _only(folder):
    session, = _status(folder)["sessions"]
    return session


def _minutes(epoch):
    return (epoch - NOW) / 60


def test_status_waiting_for_a_reset(folder):
    _wait(folder, "abc", provider="anthropic", scheduled_at=_iso(-85), fire_at=_iso(91))
    session = _only(folder)
    assert (session["state"], session["provider"], session["attempts"]) == ("waiting", "anthropic", 0)
    assert _minutes(session["next_check"]) == 91 and _minutes(session["halted_at"]) == -85


@pytest.mark.parametrize("fire_at, expected", [(-1, 59), (-59, 1), (-60, 60), (-61, 59), (0, 60), (-1441, 59)])
def test_status_next_hourly_check(folder, fire_at, expected):
    _wait(folder, "abc", fire_at=_iso(fire_at))
    session = _only(folder)
    assert session["state"] == "checking" and _minutes(session["next_check"]) == expected


def test_status_running_and_killed_attempts(folder):
    _wait(folder, "abc", fire_at=_iso(-10), attempts=2, attempt_started_at=_iso(-10))
    assert (_only(folder)["state"], _only(folder)["attempts"]) == ("resuming", 2)
    _wait(folder, "abc", fire_at=_iso(-70), attempts=2, attempt_started_at=_iso(-56))
    assert _only(folder)["state"] == "checking"  # the same limit as the `busy` outcome


def test_status_unknown_times_and_old_one_shot(folder):
    _wait(folder, "abc", fire_at="garbage")
    assert _only(folder)["next_check"] is None and _only(folder)["halted_at"] is None
    state.write_marker(folder, "abc", {"session_id": "abc", "fire_at": _iso(-5)})  # does not repeat
    assert _only(folder)["next_check"] is None


def test_status_order_and_corrupt_marker(folder):
    _wait(folder, "late", fire_at=_iso(300))
    _wait(folder, "unknown", fire_at=None)
    _wait(folder, "soon", fire_at=_iso(5))
    (folder / "broken.json").write_text("{", encoding="utf-8")
    assert [s["session_id"] for s in _status(folder)["sessions"]] == ["soon", "late", "unknown"]


def test_status_closed_providers(folder):
    state.record_provider_halt(folder, "copilot", NOW + 7200, now=NOW)
    state.record_provider_halt(folder, "anthropic", NOW + 60, now=NOW)
    assert _status(folder)["closed"] == [("anthropic", NOW + 60), ("copilot", NOW + 7200)]
    later = plugin.cli.gather_status(state, folder, now=NOW + 61, busy_seconds=1)
    assert later["closed"] == [("copilot", NOW + 7200)]


def test_status_output(folder):
    _wait(folder, "abc", provider="anthropic", scheduled_at=_iso(-85), fire_at=_iso(91), attempts=1)
    _wait(folder, "xyz", provider="zai", scheduled_at=_iso(-600), fire_at=_iso(-30))
    state.record_provider_halt(folder, "anthropic", NOW + 5400, now=NOW)

    def local(minutes):
        return datetime.fromtimestamp(NOW + minutes * 60).strftime("%Y-%m-%d %H:%M")

    assert plugin.cli.format_status(_status(folder), max_attempts=3) == f"""\
Sessions waiting to resume: 2

  xyz
    State:       checking every hour for an open provider
    Halted:      {local(-600)} (zai)
    Next check:  {local(30)}
    Attempts:    0 of 3

  abc
    State:       waiting for a provider to reopen
    Halted:      {local(-85)} (anthropic)
    Next check:  {local(91)}
    Attempts:    1 of 3

Providers counted as closed:
  anthropic      until {local(90)}

Checks only run while Hermes's scheduler does (see: hermes cron status, hermes cron list).
To cancel one: hermes autoretry cancel <session id>"""


def test_status_with_nothing_waiting(folder, autoretry, capsys, monkeypatch):
    nothing = "Sessions waiting to resume: 0\n\nProviders counted as closed: none\n"
    assert autoretry("status") == 0 and capsys.readouterr().out == nothing
    monkeypatch.setattr(plugin, "_STATE_DIR", folder / "missing")
    assert autoretry("status") == 0 and capsys.readouterr().out == nothing
    assert not (folder / "missing").exists()


def test_status_changes_no_file(folder, autoretry):
    _wait(folder, "abc", fire_at=_iso(5))
    state.record_provider_halt(folder, "zai", 1.0)  # expired: must not be pruned either

    def snapshot():
        return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()}

    before = snapshot()
    assert autoretry("status") == 0 and snapshot() == before


def test_status_names_scheduling_problems(folder):
    state.write_marker(folder, "abc", {"session_id": "abc", "provider": "zai", "unscheduled": True})
    _wait(folder, "xyz", fire_at=_iso(5), scheduler_missing=True)
    text = plugin.cli.format_status(_status(folder), max_attempts=3)
    first, second = text.split("\n  abc\n")
    assert "hermes cron status" in first and "waiting for a provider" in first
    assert "not scheduled yet" in second and "hermes --resume abc" in second
    assert "Next check:  unknown" in second


def test_cancel_a_session_without_a_job(folder, autoretry):
    state.write_marker(folder, "abc", {"session_id": "abc", "unscheduled": True})
    assert autoretry("cancel", "abc") == 0 and _waiting(folder) == []


def test_status_names_fallbacks_that_failed(folder):
    _wait(folder, "abc", fire_at=_iso(5), skip_routes=[["copilot", "gpt-5"], ["custom", "m"]])
    assert "    Not used:    copilot/gpt-5, custom/m (did not work when the session stopped)" in \
        plugin.cli.format_status(_status(folder), max_attempts=3).splitlines()
