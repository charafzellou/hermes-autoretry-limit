import ast
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from autoresume_plugin import schedule

RESET = datetime(2026, 10, 4, 3, 0, tzinfo=timezone.utc)


def test_build_cron_command_shape():
    cmd = schedule.build_cron_command(job_name="job-a", fire_at=schedule.fire_time(RESET),
                                      script_name="x.py")
    assert cmd[:4] == ["hermes", "cron", "create", "1 * * * *"]
    assert cmd[cmd.index("--timezone") + 1] == "UTC"
    assert cmd[cmd.index("--name") + 1] == "job-a" and cmd[cmd.index("--script") + 1] == "x.py"
    assert "--interpreter" not in cmd  # Hermes picks one that can import Hermes
    assert "--no-agent" in cmd and "--repeat" not in cmd  # no run limit
    assert cmd[cmd.index("--failure-deliver") + 1] == "local"


def test_fire_time_rounds_up_to_the_minute():
    assert schedule.fire_time(RESET) == RESET + timedelta(minutes=1)
    assert schedule.fire_time(RESET.replace(second=1)) == RESET + timedelta(minutes=2)
    assert schedule.fire_time(RESET.replace(minute=59)) == RESET + timedelta(hours=1)


def test_minute_is_utc_for_half_hour_offsets():
    india = timezone(timedelta(hours=5, minutes=30))
    cmd = schedule.build_cron_command(job_name="j", fire_at=schedule.fire_time(RESET).astimezone(india),
                                      script_name="x.py")
    assert cmd[3] == "1 * * * *"


def test_job_name_unique_even_for_same_session_and_time():
    names = {schedule._new_job_name("s", RESET) for _ in range(20)}
    assert len(names) == 20 and all(str(int(RESET.timestamp())) in n for n in names)


def test_generated_script_compiles_and_delegates(tmp_path, monkeypatch):
    """Valid Python (a template escaping bug only shows up as a cron crash), and
    all logic is delegated to the plugin's run_scheduled_resume."""
    monkeypatch.setattr(schedule, "_SCRIPTS_DIR", tmp_path)
    name = schedule._new_job_name("sess hop", RESET)
    written = schedule._write_resume_script("sess hop", name)
    src = written.read_text(encoding="utf-8")
    ast.parse(src)
    assert written.name.startswith("autoresume_sesshop-")
    assert "SESSION_ID = 'sess hop'" in src and f"JOB_NAME = {name!r}" in src
    assert "run_scheduled_resume(SESSION_ID, job_name=JOB_NAME)" in src
    assert "PLUGIN_DIR = " in src


def _fake_run(monkeypatch, *results):
    """`hermes` answers with ``results`` in turn; the last one repeats."""
    calls = []

    def run(cmd, **_kwargs):
        result = results[min(len(calls), len(results) - 1)]
        calls.append(cmd)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(schedule.subprocess, "run", run)
    return calls


@pytest.fixture
def scripts(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule, "_SCRIPTS_DIR", tmp_path)
    monkeypatch.setattr(schedule.time, "sleep", lambda _s: None)
    return lambda: [p.name for p in tmp_path.iterdir()]


OK = SimpleNamespace(returncode=0, stdout="Created job: abc123", stderr="")
REFUSED = SimpleNamespace(returncode=1, stdout="", stderr="boom")


def _schedule():
    return schedule.schedule_resume_job(session_id="s", resume_at=RESET)


def test_later_first_run_sets_the_minute(scripts, monkeypatch):
    calls = _fake_run(monkeypatch, OK)
    later = RESET + timedelta(minutes=11)
    job = schedule.schedule_resume_job(session_id="s", resume_at=RESET, fire_at=later)
    assert job.fire_at == later and calls[0][3] == "11 * * * *" and str(int(later.timestamp())) in job.name


def test_schedule_returns_the_job(scripts, monkeypatch):
    calls = _fake_run(monkeypatch, OK)
    job = _schedule()
    assert job.job_id == "abc123" and job.fire_at == RESET + timedelta(minutes=1)
    assert len(calls) == 1 and calls[0][calls[0].index("--name") + 1] == job.name
    assert scripts() == [calls[0][calls[0].index("--script") + 1]] and not job.scheduler_missing


@pytest.mark.parametrize("failure", [REFUSED, OSError("no hermes")])
def test_failed_creation_is_tried_once_more(scripts, monkeypatch, failure):
    calls = _fake_run(monkeypatch, failure, OK)
    assert _schedule().job_id == "abc123"
    assert len(calls) == 2 and calls[0] == calls[1] and len(scripts()) == 1


@pytest.mark.parametrize("failure", [REFUSED, OSError("no hermes")])
def test_creation_that_fails_twice_leaves_nothing_behind(scripts, monkeypatch, failure):
    calls = _fake_run(monkeypatch, failure)
    assert _schedule() is None and len(calls) == 2 and scripts() == []


def test_reason_printed_to_stdout_is_logged(scripts, monkeypatch, caplog):
    _fake_run(monkeypatch, SimpleNamespace(returncode=1, stdout="Failed to create job: disk full", stderr=""))
    assert _schedule() is None and "disk full" in caplog.text


def test_timeout_is_not_repeated_and_keeps_the_script(scripts, monkeypatch):
    """The job may exist after all: a second one would be a duplicate, and without its
    script the first would fail every hour instead of retiring."""
    calls = _fake_run(monkeypatch, schedule.subprocess.TimeoutExpired("hermes", 30))
    assert _schedule() is None and len(calls) == 1 and len(scripts()) == 1


# Printed by `hermes cron create` (exit code 0) with no gateway running.
NO_SCHEDULER = """Created job: d937ae9928d9
  Name: j
  Schedule: 1 * * * *
  Next run: 2026-12-26T20:01:00+01:00
  \u26a0  Scheduler is not ready for profile 'custom': no gateway serves it and no fresh ticker heartbeat.
     If no gateway is running: hermes gateway install
     Check status:  hermes cron status
"""


def test_missing_scheduler_is_reported(scripts, monkeypatch, caplog):
    _fake_run(monkeypatch, SimpleNamespace(returncode=0, stdout=NO_SCHEDULER, stderr=""))
    job = _schedule()
    assert job.job_id == "d937ae9928d9" and job.scheduler_missing
    assert "hermes gateway install" in caplog.text


def test_retire_job_never_removes_and_reports_failure(monkeypatch):
    calls = _fake_run(monkeypatch, SimpleNamespace(returncode=0, stdout="", stderr=""))
    assert schedule.retire_job("job-a") is True
    assert calls == [["hermes", "cron", "edit", "job-a", "--repeat", "1"]]
    for failure in (OSError("no hermes"), schedule.subprocess.TimeoutExpired("hermes", 30), REFUSED):
        _fake_run(monkeypatch, failure)
        assert schedule.retire_job("job-a") is False


def test_parse_job_id():
    out = "\x1b[32mCreated job: 65e6a4230593\x1b[0m\n  Name: x\n  Next run: 2026-10-21T02:17:52+00:00"
    assert schedule.parse_job_id(out) == "65e6a4230593"
    assert schedule.parse_job_id("Failed to create job: boom") is None


# --- removing old jobs ----------------------------------------------------------------

JOB = "hermes-autoretry-limit-s-1791082860-abc123"
# What `hermes cron remove` prints (exit code 1) for a job that does not exist.
GONE = SimpleNamespace(returncode=1, stderr="", stdout=f"Failed to remove job: Job with ID or name '{JOB}' "
                                                       "not found. Use cronjob(action='list') to inspect jobs.")


@pytest.fixture
def old_script(scripts, tmp_path):
    script = tmp_path / "autoresume_s-1791082860-abc123.py"
    script.write_text("", encoding="utf-8")
    (tmp_path / "autoresume_s-1791082860-other1.py").write_text("", encoding="utf-8")
    (tmp_path / "users_own.py").write_text("", encoding="utf-8")
    return script


def test_script_path_matches_the_one_written(scripts):
    name = schedule._new_job_name("sess hop", RESET)
    assert schedule._write_resume_script("sess hop", name) == schedule._script_path(name)


@pytest.mark.parametrize("answer", [OK, GONE])
def test_remove_job_deletes_job_and_script(old_script, scripts, monkeypatch, caplog, answer):
    calls = _fake_run(monkeypatch, answer)
    assert schedule.remove_job(JOB) is True
    assert calls == [["hermes", "cron", "remove", JOB]]
    assert sorted(scripts()) == ["autoresume_s-1791082860-other1.py", "users_own.py"] and not caplog.records
    assert schedule.remove_job(JOB) is True  # script already gone


@pytest.mark.parametrize("failure", [REFUSED, OSError("no hermes"), schedule.subprocess.TimeoutExpired("hermes", 30)])
def test_script_stays_if_the_job_could_not_be_removed(old_script, monkeypatch, failure):
    _fake_run(monkeypatch, failure)
    assert schedule.remove_job(JOB) is False and old_script.exists()


@pytest.mark.parametrize("name", ["", "backup", "hermes-autoretry-limit-", "hermes-autoretry-limit-../../x",
                                  "hermes-autoretry-limit-a/b", "x-hermes-autoretry-limit-a", JOB + "\n"])
def test_only_our_own_jobs_can_be_removed(old_script, scripts, monkeypatch, name):
    calls = _fake_run(monkeypatch, OK)
    assert schedule.remove_job(name) is False and calls == [] and len(scripts()) == 3
