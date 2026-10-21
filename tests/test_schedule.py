from datetime import datetime, timezone

from autoresume_plugin import schedule

RESET = datetime(2026, 10, 4, 3, 0, tzinfo=timezone.utc)


def test_build_cron_command_shape():
    cmd = schedule.build_cron_command(session_id="20261003_abc", resume_at=RESET,
                                      script_name="autoresume_20261003_abc.py")
    assert cmd[:4] == ["hermes", "cron", "create", "2026-10-04T03:01:00+00:00"]
    assert cmd[cmd.index("--script") + 1] == "autoresume_20261003_abc.py"
    assert "--no-agent" in cmd and cmd[cmd.index("--repeat") + 1] == "1"
    assert cmd[cmd.index("--failure-deliver") + 1] == "local"


def test_job_name_unique_per_fire_time():
    a = schedule.build_cron_command(session_id="s", resume_at=RESET, script_name="x.py")
    b = schedule.build_cron_command(session_id="s", resume_at=RESET.replace(hour=8), script_name="x.py")
    assert a[a.index("--name") + 1] != b[b.index("--name") + 1]


def test_interpreter_passed_when_known():
    cmd = schedule.build_cron_command(session_id="s", resume_at=RESET, script_name="x.py",
                                      interpreter="C:/py/python.exe")
    assert cmd[cmd.index("--interpreter") + 1] == "C:/py/python.exe"


def test_no_interpreter_flag_when_unknown():
    cmd = schedule.build_cron_command(session_id="s", resume_at=RESET, script_name="x.py")
    assert "--interpreter" not in cmd


def test_generated_script_compiles_and_delegates(tmp_path, monkeypatch):
    """Valid Python (a template escaping bug only shows up as a cron crash), and
    all logic is delegated to the plugin's run_scheduled_resume."""
    import ast

    monkeypatch.setattr(schedule, "_SCRIPTS_DIR", tmp_path)
    written = schedule._write_resume_script("sess hop")
    src = written.read_text(encoding="utf-8")
    ast.parse(src)
    assert written.name == "autoresume_sesshop.py"
    assert "SESSION_ID = 'sess hop'" in src
    assert "run_scheduled_resume(SESSION_ID)" in src
    assert "PLUGIN_DIR = " in src


def test_parse_job_id():
    out = "\x1b[32mCreated job: 65e6a4230593\x1b[0m\n  Name: x\n  Next run: 2026-10-21T02:17:52+00:00"
    assert schedule.parse_job_id(out) == "65e6a4230593"
    assert schedule.parse_job_id("Failed to create job: boom") is None
