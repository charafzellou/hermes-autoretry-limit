import ast
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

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


def _fake_run(monkeypatch, result):
    calls = []

    def run(cmd, **_kwargs):
        calls.append(cmd)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(schedule.subprocess, "run", run)
    return calls


def test_schedule_returns_job_and_none_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule, "_SCRIPTS_DIR", tmp_path)
    calls = _fake_run(monkeypatch, SimpleNamespace(returncode=0, stdout="Created job: abc123", stderr=""))
    job = schedule.schedule_resume_job(session_id="s", resume_at=RESET)
    assert job.job_id == "abc123" and job.fire_at == RESET + timedelta(minutes=1)
    assert calls[0][calls[0].index("--name") + 1] == job.name
    _fake_run(monkeypatch, SimpleNamespace(returncode=1, stdout="", stderr="boom"))
    assert schedule.schedule_resume_job(session_id="s", resume_at=RESET) is None
    _fake_run(monkeypatch, OSError("no hermes"))
    assert schedule.schedule_resume_job(session_id="s", resume_at=RESET) is None


def test_retire_job_never_removes_and_reports_failure(monkeypatch):
    calls = _fake_run(monkeypatch, SimpleNamespace(returncode=0, stdout="", stderr=""))
    assert schedule.retire_job("job-a") is True
    assert calls == [["hermes", "cron", "edit", "job-a", "--repeat", "1"]]
    _fake_run(monkeypatch, OSError("no hermes"))
    assert schedule.retire_job("job-a") is False


def test_parse_job_id():
    out = "\x1b[32mCreated job: 65e6a4230593\x1b[0m\n  Name: x\n  Next run: 2026-10-21T02:17:52+00:00"
    assert schedule.parse_job_id(out) == "65e6a4230593"
    assert schedule.parse_job_id("Failed to create job: boom") is None
