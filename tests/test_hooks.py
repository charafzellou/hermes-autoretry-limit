import time
from datetime import datetime, timedelta, timezone

from types import SimpleNamespace

import pytest

import autoresume_plugin as plugin
from autoresume_plugin import state
from autoresume_plugin.limits import Window
from autoresume_plugin.schedule import ScheduledJob, fire_time

H = 3600


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Isolated state dir, no network, a fake config.yaml, cron calls captured."""
    scheduled = []
    monkeypatch.setattr(plugin, "_STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(plugin.limits, "_CACHE", {})
    monkeypatch.setattr(plugin, "_LAST_RECOVERY_CHECK", None)
    monkeypatch.setattr(plugin, "_RETRY_THREAD", None)
    monkeypatch.setattr(plugin, "_retry_loop", lambda: None)  # no real background work in tests
    plugin._PENDING.clear()
    plugin._LEFT_TO_HERMES.clear()

    def fake_schedule(*, session_id, resume_at, fire_at):
        scheduled.append((session_id, resume_at))
        n = len(scheduled)
        return ScheduledJob(f"job-{n}", f"name-{n}", fire_at)

    monkeypatch.setattr(plugin, "schedule_resume_job", fake_schedule)
    windows = {"openai-codex": [Window("Session", 100.0, time.time() + 3 * H)]}
    monkeypatch.setattr(plugin.limits, "fetch_windows_cached", lambda p: windows.get(p, []))
    config = {"model": {"provider": "openai-codex", "default": "gpt-5"}}
    monkeypatch.setattr(plugin, "_load_hermes_config", lambda: config)
    notes = []  # (target, title, body, in background?)
    monkeypatch.setattr(plugin.notify, "send", lambda *note: notes.append((*note, False)))
    monkeypatch.setattr(plugin.notify, "send_in_background", lambda *note: notes.append((*note, True)))
    monkeypatch.setattr(plugin, "remove_job", lambda name: pytest.fail(f"unexpected removal of {name}"))
    return {"scheduled": scheduled, "windows": windows, "config": config, "notes": notes}


def _halt_turn(session_id="sess-1", provider="openai-codex", turn_id="t1"):
    """Simulate Hermes for one failed attempt: classifier transform, then observer."""
    verdict = plugin.on_transform_api_error_classification(
        provider=provider, model="gpt-5", status_code=429, error_message="usage_limit_reached")
    plugin.on_api_request_error(provider=provider, session_id=session_id,
                                reason=(verdict or {}).get("reason", "rate_limit"), platform="cli",
                                turn_id=turn_id)
    return verdict


def _marker(sid="sess-1"):
    return state.read_marker(plugin._STATE_DIR, sid)


def test_transform_returns_fail_fast_verdict_and_stashes(env):
    verdict = plugin.on_transform_api_error_classification(
        provider="zai", model="glm-4.6", status_code=429, error_message="1308 Usage limit reached")
    assert verdict["reason"] == "billing"
    assert verdict["retryable"] is False
    assert verdict["should_fallback"] is True
    assert "zai" in plugin._PENDING


def test_transform_declines_short_throttle(env, monkeypatch):
    monkeypatch.setattr(plugin.limits, "fetch_windows_cached",
                        lambda p: [Window("Session", 10.0, time.time() + 3600)])
    assert plugin.on_transform_api_error_classification(
        provider="anthropic", model="claude-opus", status_code=429,
        error_message="per-minute rate limit") is None
    assert plugin._PENDING == {}


def test_no_fallback_chain_waits_once_while_resume_pending(env):
    _halt_turn()
    _halt_turn()  # second halt while the first resume is still in the future
    assert len(env["scheduled"]) == 1
    marker = _marker()
    assert marker["provider"] == "openai-codex" and marker["job_id"] == "job-1"
    assert marker["mode"] == "wait" and marker["job_name"] == "name-1"
    fire_at = plugin._iso_epoch(marker["fire_at"])
    assert fire_at % 60 == 0 and 60 <= fire_at - plugin._iso_epoch(marker["reset_at"]) < 120


def test_reschedules_after_stale_marker(env):
    _halt_turn()
    marker = _marker()
    marker["fire_at"] = "2000-01-01T00:00:00+00:00"  # its checks have started
    state.write_marker(plugin._STATE_DIR, "sess-1", marker)
    _halt_turn()
    assert len(env["scheduled"]) == 2 and _marker()["job_name"] == "name-2"  # the newer job owns it


def test_failover_mode_schedules_nothing_and_records_halt(env):
    env["config"]["fallback_providers"] = [{"provider": "zai", "model": "glm-4.6"}]
    env["windows"]["zai"] = [Window("5-hour", 10.0, time.time() + H)]
    _halt_turn()
    assert env["scheduled"] == [] and _marker() is None
    assert "openai-codex" in state.provider_halts(plugin._STATE_DIR)


def test_unknown_usage_provider_counts_as_usable(env):
    env["config"]["fallback_providers"] = [{"provider": "copilot", "model": "gpt-5"}]
    _halt_turn()
    assert env["scheduled"] == []


def test_recently_halted_provider_without_usage_api_is_not_usable(env):
    env["config"]["fallback_providers"] = [{"provider": "copilot", "model": "gpt-5"}]
    state.record_provider_halt(plugin._STATE_DIR, "copilot", time.time() + 1800)
    _halt_turn()
    (_, resume_at), = env["scheduled"]
    assert abs(resume_at.timestamp() - (time.time() + 1800)) < 5  # earliest reopen: copilot, not codex's 3 h


def test_wait_mode_picks_earliest_reopen_across_routes(env):
    env["config"]["fallback_providers"] = [{"provider": "zai", "model": "glm-4.6"}]
    env["windows"]["zai"] = [Window("5-hour", 100.0, time.time() + H)]
    _halt_turn()
    (_, resume_at), = env["scheduled"]
    assert abs(resume_at.timestamp() - (time.time() + H)) < 5


def test_ignores_without_stash(env):
    plugin.on_api_request_error(provider="openai-codex", session_id="s", reason="billing")
    assert env["scheduled"] == []


def test_requires_our_verdict_reason(env):
    plugin.on_transform_api_error_classification(
        provider="openai-codex", model="gpt-5", status_code=429, error_message="usage_limit_reached")
    plugin.on_api_request_error(provider="openai-codex", session_id="s", reason="rate_limit")
    assert env["scheduled"] == []


def test_failed_scheduling_stores_a_marker_without_a_job(env, monkeypatch):
    monkeypatch.setattr(plugin, "schedule_resume_job", lambda **kw: None)
    _halt_turn()
    marker = _marker()
    assert marker["unscheduled"] and marker["provider"] == "openai-codex" and marker["platform"] == "cli"
    assert "job_name" not in marker and "fire_at" not in marker
    assert plugin._iso_epoch(marker["reset_at"]) > time.time() + 2.9 * H


def test_failed_scheduling_keeps_existing_marker(env, monkeypatch):
    _due_marker()
    before = _marker()
    monkeypatch.setattr(plugin, "schedule_resume_job", lambda **kw: None)
    _halt_turn()
    assert _marker() == before  # the older job's hourly checks go on


def test_register_registers_hooks():
    seen = []

    class Ctx:
        def register_hook(self, name, cb):
            seen.append(name)

        def register_cli_command(self, name, help, setup_fn, handler_fn):
            seen.append(name)

    plugin.register(Ctx())
    assert seen == ["transform_api_error_classification", "api_request_error", "pre_llm_call",
                    "post_api_request", "on_session_end", "autoretry"]


def test_successful_call_clears_pending_resume(env):
    _halt_turn()
    assert _marker() is not None
    plugin.on_post_api_request(session_id="sess-1", provider="zai")
    assert _marker() is None


def test_successful_call_without_marker_is_noop(env):
    plugin.on_post_api_request(session_id="nobody", provider="zai")
    plugin.on_post_api_request(session_id=None)


def _halts():
    return state.provider_halts(plugin._STATE_DIR)


def test_success_on_the_provider_clears_its_halt_for_all_sessions(env):
    _halt_turn()
    assert "openai-codex" in _halts()
    plugin.on_post_api_request(session_id="other", provider="zai", started_at=time.time() + 1)
    assert "openai-codex" in _halts()  # another provider's success proves nothing
    plugin.on_post_api_request(session_id="other", provider="codex", started_at=time.time() + 1)
    assert _halts() == {} and _marker() is not None  # sess-1 itself has not progressed


def test_retry_on_another_credential_clears_the_halt(env):
    began = time.time() - 5
    plugin.on_transform_api_error_classification(
        provider="openai-codex", model="gpt-5", status_code=429, error_message="usage_limit_reached")
    plugin.on_api_request_error(provider="openai-codex", session_id="sess-1", reason="billing",
                                started_at=began, api_request_id="t1:api:1")
    plugin.on_post_api_request(session_id="old", provider="openai-codex", started_at=began,
                               api_request_id="t0:api:9")
    assert "openai-codex" in _halts()  # an older call of another session finishing late
    plugin.on_post_api_request(session_id="sess-1", provider="openai-codex", started_at=began,
                               api_request_id="t1:api:1")
    assert _halts() == {} and _marker() is None


def test_marker_and_halt_cleanup_fail_independently(env, monkeypatch):
    def broken(*_a, **_k):
        raise OSError("disk")

    _halt_turn()
    with monkeypatch.context() as m:
        m.setattr(state, "delete_marker", broken)
        plugin.on_post_api_request(session_id="sess-1", provider="openai-codex", started_at=time.time() + 1)
    assert _halts() == {} and _marker() is not None
    monkeypatch.setattr(state, "clear_provider_halt", broken)
    plugin.on_post_api_request(session_id="sess-1", provider="openai-codex", started_at=time.time() + 1)
    assert _marker() is None


def _due_marker(**extra):
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    marker = {"session_id": "sess-1", "provider": "openai-codex", "mode": "wait",
              "reset_at": past.isoformat(), "fire_at": past.isoformat(), "job_id": "job-0",
              "job_name": "name-0"}
    marker.update(extra)
    state.write_marker(plugin._STATE_DIR, "sess-1", {k: v for k, v in marker.items() if v is not None})


@pytest.fixture
def events(monkeypatch):
    """Retirements and launches, in order."""
    seen = []
    monkeypatch.setattr(plugin, "retire_job", lambda name: seen.append(("retire", name)) or True)
    monkeypatch.setattr(plugin, "_launch_resume", lambda sid, prompt: seen.append(("launch", sid)) or 0)
    monkeypatch.setattr(plugin.time, "sleep", lambda _s: None)
    return seen


def _run(job_name="name-0"):
    return plugin.run_scheduled_resume("sess-1", job_name=job_name)


def _open_a_route(env):
    env["config"]["fallback_providers"] = [{"provider": "copilot", "model": "gpt-5"}]  # unknown usage = open


def test_obsolete_without_marker_retires(env, events):
    assert _run() == "obsolete" and events == [("retire", "name-0")]


def test_obsolete_when_already_resumed_retires(env, events):
    _due_marker(resumed_at="2026-01-01T00:00:00+00:00")
    assert _run() == "obsolete" and events == [("retire", "name-0")]


def test_obsolete_when_a_newer_job_owns_the_session(env, events):
    _open_a_route(env)
    _due_marker(job_name="name-9")
    assert _run() == "obsolete" and events == [("retire", "name-0")]
    assert "resumed_at" not in _marker()


def test_job_firing_before_its_marker_is_written_does_not_retire(env, events, monkeypatch):
    monkeypatch.setattr(plugin.time, "sleep", lambda _s: _due_marker())
    assert _run() == "hop" and events == []


def test_early_run_keeps_repeating(env, events):
    _due_marker(fire_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat())
    assert _run() == "early" and events == []


def test_closed_checks_continue_while_cron_create_fails(env, events, monkeypatch):
    def broken(**_kwargs):
        raise AssertionError("a closed check must not create a job")

    monkeypatch.setattr(plugin, "schedule_resume_job", broken)
    _due_marker()
    before = _marker()
    assert [_run(), _run()] == ["hop", "hop"]
    assert events == [] and _marker() == before


def test_crashed_check_leaves_the_job_in_charge(env, events, monkeypatch):
    _due_marker()
    _open_a_route(env)
    with monkeypatch.context() as m:
        m.setattr(plugin, "_routes", lambda: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            _run()
    assert events == []  # not retired
    assert _run() == "resumed"


def test_successful_resume_retires_after_the_launch(env, events):
    _open_a_route(env)
    _due_marker()
    assert _run() == "resumed" and _marker() is None
    assert events == [("launch", "sess-1"), ("retire", "name-0")]
    assert _run() == "obsolete"  # a later run never double-resumes
    assert events.count(("launch", "sess-1")) == 1


def _local(epoch):
    return datetime.fromtimestamp(epoch).astimezone().strftime("%Y-%m-%d %H:%M %z")


def test_resume_prompt_gives_both_times_and_instructions():
    halted, resumed = 1_800_000_000.0, 1_800_000_000.0 + 3 * 24 * H
    marker = {"scheduled_at": datetime.fromtimestamp(halted, tz=timezone.utc).isoformat()}
    prompt = plugin._resume_prompt(marker, resumed)
    assert f"interrupted by a usage limit at {_local(halted)} and" in prompt
    assert f"resumed automatically at {_local(resumed)}." in prompt
    for part in ("My last request still stands", "Check the current state of files and running processes",
                 "don't repeat finished work", "already complete, say so and stop"):
        assert part in prompt


@pytest.mark.parametrize("marker", [{}, {"scheduled_at": None}, {"scheduled_at": "garbage"}])
def test_resume_prompt_without_a_readable_halt_time(marker):
    prompt = plugin._resume_prompt(marker, 1_800_000_000.0)
    assert prompt.startswith("This session was interrupted by a usage limit and resumed automatically at ")


def test_launch_passes_the_prompt_as_one_argument(env, monkeypatch):
    calls = []
    monkeypatch.setattr(plugin, "retire_job", lambda name: True)
    monkeypatch.setattr(plugin.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or SimpleNamespace(
        returncode=0, stdout="", stderr=""))
    _open_a_route(env)
    halted = datetime.now(timezone.utc) - timedelta(hours=5)
    _due_marker(scheduled_at=halted.isoformat())
    assert _run() == "resumed"
    (cmd,) = calls
    assert cmd[:3] == ["hermes", "chat", "-q"] and cmd[4:] == ["--oneshot", "--resume", "sess-1", "-Q"]
    assert _local(halted.timestamp()) in cmd[3]


def test_failed_retirement_still_resumes_and_is_retried(env, events, monkeypatch, capsys):
    monkeypatch.setattr(plugin, "retire_job", lambda name: events.append(("retire", name)))
    _open_a_route(env)
    _due_marker()
    assert _run() == "resumed" and _run() == "obsolete"
    assert events == [("launch", "sess-1"), ("retire", "name-0"), ("retire", "name-0")]
    assert "could not retire job name-0" in capsys.readouterr().out


def test_old_one_shot_hands_over_to_an_hourly_job(env, events):
    _due_marker(job_name=None)
    assert _run(job_name=None) == "hop"
    (_, next_check), = env["scheduled"]
    assert abs(next_check.timestamp() - (time.time() + H)) < 5
    assert _marker()["job_name"] == "name-1" and plugin._iso_epoch(_marker()["fire_at"]) > time.time()
    assert _run(job_name=None) == "obsolete" and events == []  # the hourly job owns it now


def test_old_one_shot_handover_failure_is_reported(env, events, monkeypatch, capsys):
    monkeypatch.setattr(plugin, "schedule_resume_job", lambda **kw: None)
    _due_marker(job_name=None)
    assert _run(job_name=None) == "hop_failed"
    assert "hermes --resume sess-1" in capsys.readouterr().out


def test_old_one_shot_resumes_when_a_route_is_open(env, events):
    _open_a_route(env)
    _due_marker(job_name=None)
    assert _run(job_name=None) == "resumed" and events == [("launch", "sess-1")]


# --- resume attempts ---------------------------------------------------------------


@pytest.fixture
def attempt(env, events, monkeypatch):
    """Due session with an open route. ``attempt.code``/``attempt.during`` control what the
    resumed process does; ``attempt.prompts`` are the messages it was given."""
    ns = SimpleNamespace(code=1, during=lambda: None, prompts=[], events=events)

    def launch(sid, prompt):
        ns.prompts.append(prompt)
        plugin.on_pre_llm_call(session_id=sid, turn_id="own", user_message=prompt)
        plugin.on_post_api_request(session_id=sid, provider="copilot", turn_id="own")
        ns.during()
        return ns.code

    monkeypatch.setattr(plugin, "_launch_resume", launch)
    _open_a_route(env)
    _due_marker()
    return ns


def _run_at(hours):
    return plugin.run_scheduled_resume("sess-1", job_name="name-0", now=time.time() + hours * H)


def _killed():
    raise KeyboardInterrupt  # nothing after the launch runs, as when Hermes kills the tree


def test_failed_attempt_is_retried_and_the_retry_says_so(attempt, capsys):
    assert _run_at(0) == "resume_failed"
    out = capsys.readouterr().out
    assert "attempt 1 of 3 failed, trying again" in out and "hermes --resume sess-1" in out
    assert _marker()["attempts"] == 1 and "attempt_started_at" not in _marker() and attempt.events == []
    attempt.code = 0
    assert _run_at(1) == "resumed"
    assert _marker() is None and attempt.events == [("retire", "name-0")]
    assert "previous automatic attempt" not in attempt.prompts[0]
    assert "previous automatic attempt to resume it was cut off" in attempt.prompts[1]


def test_third_failure_gives_up(attempt, capsys):
    assert [_run_at(h) for h in range(3)] == ["resume_failed"] * 3
    assert "attempt 3 of 3 failed, giving up; resume manually" in capsys.readouterr().out
    assert _marker() is None and attempt.events == [("retire", "name-0")]
    assert _run_at(3) == "obsolete" and len(attempt.prompts) == 3


def test_killed_attempts_are_busy_then_retried_then_given_up(attempt, capsys):
    attempt.during = _killed
    for hour in (0, 2, 4):
        with pytest.raises(KeyboardInterrupt):
            _run_at(hour)
        assert _marker()["attempt_turn"] == "own"  # its successful call kept the marker
        assert _run_at(hour + 0.3) == "busy"
    assert len(attempt.prompts) == 3 and attempt.events == []
    assert _run_at(6) == "gave_up" and len(attempt.prompts) == 3
    assert "hermes --resume sess-1" in capsys.readouterr().out
    assert _marker() is None and attempt.events == [("retire", "name-0")]


def test_closed_checks_do_not_count_as_attempts(env, attempt):
    assert _run_at(0) == "resume_failed"
    env["config"]["fallback_providers"] = []
    state.record_provider_halt(plugin._STATE_DIR, "openai-codex", time.time() + 100 * H)
    assert [_run_at(h) for h in (1, 2, 3)] == ["hop"] * 3
    assert _marker()["attempts"] == 1


@pytest.mark.parametrize("code, outcome", [(0, "resumed"), (1, "obsolete")])
def test_user_continuing_during_an_attempt_ends_it(attempt, code, outcome):
    attempt.code = code
    attempt.during = lambda: plugin.on_post_api_request(session_id="sess-1", provider="zai", turn_id="users")
    assert _run_at(0) == outcome
    assert _marker() is None and attempt.events == [("retire", "name-0")]


def test_new_halt_during_an_attempt_hands_over_with_a_fresh_count(env, attempt):
    def halt():
        env["config"]["fallback_providers"] = []
        _halt_turn()

    attempt.during = halt
    assert _run_at(0) == "obsolete"
    assert _marker()["job_name"] == "name-1" and "attempts" not in _marker()
    assert attempt.events == [("retire", "name-0")]


def test_user_continuing_after_a_killed_attempt_cancels_the_retry(attempt):
    attempt.during = _killed
    with pytest.raises(KeyboardInterrupt):
        _run_at(0)
    plugin.on_pre_llm_call(session_id="sess-1", turn_id="users", user_message="carry on")
    plugin.on_post_api_request(session_id="sess-1", provider="zai", turn_id="users")
    assert _marker() is None and _run_at(2) == "obsolete"


def test_other_sessions_do_not_touch_a_running_attempt(attempt):
    attempt.during = lambda: plugin.on_post_api_request(session_id="sess-2", provider="zai", turn_id="x")
    assert _run_at(0) == "resume_failed" and _marker()["attempts"] == 1


def test_pre_llm_call_fails_open_and_adds_nothing_to_the_turn(attempt, monkeypatch):
    monkeypatch.setattr(state, "read_marker", lambda *_a: 1 / 0)
    assert plugin.on_pre_llm_call(session_id="sess-1", turn_id="t", user_message="hi") is None


def test_old_one_shot_failure_is_not_retried(env, events, monkeypatch, capsys):
    monkeypatch.setattr(plugin, "_launch_resume", lambda sid, prompt: 1)
    _open_a_route(env)
    _due_marker(job_name=None)
    assert _run(job_name=None) == "resume_failed" and _run(job_name=None) == "obsolete"
    assert "hermes --resume sess-1" in capsys.readouterr().out


# --- the session moves on in the middle of a run ----------------------------------------


@pytest.mark.parametrize("job_name", ["name-0", None])
def test_user_continuing_during_the_check_prevents_the_launch(env, attempt, monkeypatch, job_name):
    _due_marker(job_name=job_name)
    real = plugin._resume_prompt

    def progress_first(*args, **kwargs):
        state.delete_marker(plugin._STATE_DIR, "sess-1")
        return real(*args, **kwargs)

    if job_name:
        monkeypatch.setattr(plugin, "_resume_prompt", progress_first)
    else:
        monkeypatch.setattr(plugin.failover, "first_open_route",
                            lambda *a, **k: state.delete_marker(plugin._STATE_DIR, "sess-1"))
    assert _run(job_name=job_name) == "obsolete"
    assert attempt.prompts == [] and _marker() is None


def test_one_shot_handover_does_not_revive_a_deleted_marker(env, events, monkeypatch):
    real = plugin.schedule_resume_job

    def progress_meanwhile(**kwargs):
        state.delete_marker(plugin._STATE_DIR, "sess-1")
        return real(**kwargs)

    monkeypatch.setattr(plugin, "schedule_resume_job", progress_meanwhile)
    _due_marker(job_name=None)
    assert _run(job_name=None) == "obsolete" and _marker() is None


# --- maximum wait ---------------------------------------------------------------------


def _set_max_wait(env, value):
    env["config"]["plugins"] = {"entries": {"hermes-autoretry-limit": {"settings": {"max_wait_hours": value}}}}


def _halt_reopening_in(env, hours):
    env["windows"]["openai-codex"] = [Window("Session", 100.0, time.time() + hours * H)]
    _halt_turn()


def test_default_maximum_covers_the_longest_month(env):
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    longest = plugin.limits.next_month_start_epoch(start.timestamp()) - start.timestamp()
    assert longest == 31 * 24 * H == plugin._max_wait_seconds()
    _halt_reopening_in(env, 31 * 24 - 0.01)
    assert len(env["scheduled"]) == 1


def test_reset_beyond_the_maximum_is_not_scheduled(env, caplog):
    _set_max_wait(env, 48)
    _halt_reopening_in(env, 7 * 24)
    assert env["scheduled"] == [] and _marker() is None
    assert "hermes --resume sess-1" in caplog.text and "max_wait_hours" in caplog.text


def test_zero_removes_the_maximum(env):
    _set_max_wait(env, 0)
    _halt_reopening_in(env, 60 * 24)
    assert len(env["scheduled"]) == 1


@pytest.mark.parametrize("value, hours", [(24, 24), (1.5, 1.5), ("36", 36)])
def test_max_wait_setting(env, value, hours):
    _set_max_wait(env, value)
    assert plugin._max_wait_seconds() == hours * H


@pytest.mark.parametrize("value", ["soon", -1, True, [], float("nan"), float("inf")])
def test_invalid_max_wait_counts_as_the_default(env, caplog, value):
    _set_max_wait(env, value)
    assert plugin._max_wait_seconds() == 31 * 24 * H and "not a number of hours" in caplog.text


@pytest.mark.parametrize("config", [None, [], {"entries": None}, {"entries": {"hermes-autoretry-limit": 5}}])
def test_unusual_config_has_the_default_maximum(env, config):
    env["config"]["plugins"] = config
    assert plugin._max_wait_seconds() == 31 * 24 * H


def _waited(hours, **extra):
    halted = datetime.now(timezone.utc) - timedelta(hours=hours)
    _due_marker(scheduled_at=halted.isoformat(), **extra)


def test_resume_expires_after_the_maximum(env, attempt, capsys):
    _waited(40 * 24)
    assert _run() == "expired" and attempt.prompts == []
    assert "hermes --resume sess-1" in capsys.readouterr().out
    assert _marker() is None and attempt.events == [("retire", "name-0")]


def test_first_check_after_a_full_month_still_resumes(attempt):
    attempt.code = 0
    _waited(31 * 24 + 0.05)
    assert _run() == "resumed"


def test_lowered_maximum_expires_a_wait_that_is_not_due(env, attempt):
    _set_max_wait(env, 24)
    _waited(30, fire_at=(datetime.now(timezone.utc) + timedelta(days=5)).isoformat())
    assert _run() == "expired"


@pytest.mark.parametrize("scheduled_at", [None, "garbage"])
def test_unknown_halt_time_never_expires(env, attempt, scheduled_at):
    attempt.code = 0
    _set_max_wait(env, 1)
    _due_marker(scheduled_at=scheduled_at)
    assert _run() == "resumed"


def test_no_maximum_never_expires(env, attempt):
    attempt.code = 0
    _set_max_wait(env, 0)
    _waited(400 * 24)
    assert _run() == "resumed"


def test_running_attempt_does_not_expire(env, attempt):
    _waited(40 * 24, attempts=1, attempt_started_at=datetime.now(timezone.utc).isoformat())
    assert _run() == "busy" and _marker() is not None


def test_old_one_shot_expires_too(env, events):
    _waited(40 * 24, job_name=None)
    assert _run(job_name=None) == "expired" and _marker() is None and events == []


def test_cancelling_during_an_attempt_prevents_a_retry(attempt):
    attempt.during = lambda: state.delete_marker(plugin._STATE_DIR, "sess-1")
    assert _run_at(0) == "obsolete" and attempt.events == [("retire", "name-0")]
    assert _run_at(1) == "obsolete" and len(attempt.prompts) == 1


def test_cancelled_session_can_wait_again_after_a_new_halt(env):
    _halt_turn()
    state.delete_marker(plugin._STATE_DIR, "sess-1")
    _halt_turn()
    assert len(env["scheduled"]) == 2 and _marker()["job_name"] == "name-2"


# --- sessions whose job could not be created ----------------------------------------------


@pytest.fixture
def recovery(env, monkeypatch):
    """Sess-1 halted and has no job; its next try is due. Background work runs at once."""
    class SyncThread:
        def __init__(self, target, args, **_kwargs):
            self.start = lambda: target(*args)
            self.is_alive = lambda: False

    monkeypatch.setattr(plugin.threading, "Thread", SyncThread)
    monkeypatch.setattr(plugin, "_retry_loop", plugin._retry_round)
    ns = SimpleNamespace(works=True, during=lambda: None, tries=0, scheduled=env["scheduled"])
    real = plugin.schedule_resume_job

    def schedule(**kwargs):
        ns.tries += 1
        ns.during()
        return real(**kwargs) if ns.works else None

    monkeypatch.setattr(plugin, "schedule_resume_job", schedule)
    ns.works = False
    _halt_turn()
    ns.works, ns.tries = True, 0
    _change_marker(tried_at=time.time() - 301)
    return ns


def _change_marker(**changes):
    state.write_marker(plugin._STATE_DIR, "sess-1", {**_marker(), **changes})


def _other_session_calls(monkeypatch, failed=False):
    monkeypatch.setattr(plugin, "_LAST_RECOVERY_CHECK", None)
    if failed:
        plugin.on_api_request_error(provider="openrouter", session_id="other", reason="server_error")
    else:
        plugin.on_post_api_request(session_id="other", provider="openrouter")


@pytest.mark.parametrize("failed", [False, True])
def test_any_call_in_another_session_schedules_it(recovery, monkeypatch, failed):
    before = _marker()
    _other_session_calls(monkeypatch, failed)
    marker = _marker()
    assert marker["job_name"] == "name-1" and marker["fire_at"]
    assert "unscheduled" not in marker and "tried_at" not in marker
    assert marker["scheduled_at"] == before["scheduled_at"]  # still the time of the halt
    (_, resume_at), = recovery.scheduled
    assert resume_at.isoformat() == before["reset_at"]


def test_reset_that_passed_meanwhile_is_due_now(recovery, monkeypatch):
    _change_marker(reset_at="2020-01-01T00:00:00+00:00")
    _other_session_calls(monkeypatch)
    assert 0 <= plugin._iso_epoch(_marker()["fire_at"]) - time.time() <= 120


def test_recovery_waits_five_minutes_between_tries(recovery, monkeypatch):
    recovery.works = False
    _other_session_calls(monkeypatch)
    _other_session_calls(monkeypatch)
    assert recovery.tries == 1 and _marker()["unscheduled"]
    _change_marker(tried_at=time.time() - 301)
    recovery.works = True
    _other_session_calls(monkeypatch)
    assert recovery.tries == 2 and _marker()["job_name"]


def test_one_process_looks_at_most_once_a_minute(recovery):
    plugin.on_post_api_request(session_id="other", provider="openrouter")  # the halt has just looked
    assert recovery.tries == 0


def test_two_processes_create_one_job(recovery, monkeypatch):
    recovery.during = lambda: plugin._schedule_unscheduled(["sess-1"])  # the other one, meanwhile
    _other_session_calls(monkeypatch)
    assert recovery.tries == 1 and _marker()["job_name"] == "name-1"


def test_session_that_continued_is_not_scheduled(recovery, monkeypatch):
    plugin.on_post_api_request(session_id="sess-1", provider="openai-codex")
    _other_session_calls(monkeypatch)
    assert recovery.tries == 0 and _marker() is None


def test_session_that_continues_during_the_try_stays_cleared(recovery, monkeypatch):
    recovery.during = lambda: state.delete_marker(plugin._STATE_DIR, "sess-1")
    _other_session_calls(monkeypatch)
    assert recovery.tries == 1 and _marker() is None


def test_new_halt_schedules_at_once(recovery):
    _halt_turn()
    assert _marker()["job_name"] == "name-1" and "unscheduled" not in _marker()


def test_recovery_never_reaches_hermes(recovery, monkeypatch, caplog):
    def broken(**_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(plugin, "schedule_resume_job", broken)
    _other_session_calls(monkeypatch)
    monkeypatch.setattr(state, "waiting_markers", lambda *_a: 1 / 0)
    _other_session_calls(monkeypatch)
    assert "boom" in caplog.text and "ZeroDivisionError" in caplog.text


class _Recorder:
    """Stands in for threading.Thread and never ends."""
    made: list = []

    def __init__(self, **kwargs):
        self.made.append(kwargs)

    def start(self):
        self.made.append("started")

    def is_alive(self):
        return True


def test_recovery_runs_beside_the_turn_in_one_thread(env, monkeypatch):
    monkeypatch.setattr(_Recorder, "made", [])
    monkeypatch.setattr(plugin.threading, "Thread", _Recorder)
    _other_session_calls(monkeypatch)
    assert _Recorder.made == []  # nothing to do
    monkeypatch.setattr(plugin, "schedule_resume_job", lambda **kw: None)
    _halt_turn()  # starts it at once, although this process has just looked
    _halt_turn()
    _other_session_calls(monkeypatch)
    (kwargs, started) = _Recorder.made
    assert kwargs["daemon"] is True and started == "started"


def test_background_loop_needs_no_further_calls(env, monkeypatch):
    rounds = iter([True, True, False])
    naps = []
    monkeypatch.undo()  # the real loop
    monkeypatch.setattr(plugin, "_retry_round", lambda: next(rounds))
    monkeypatch.setattr(plugin.time, "sleep", naps.append)
    plugin._retry_loop()
    assert naps == [60, 60]


def test_a_round_goes_on_until_every_session_has_a_job(recovery):
    recovery.works = False
    assert plugin._retry_round() is True and plugin._retry_round() is True
    assert recovery.tries == 1  # the second round was within five minutes
    _change_marker(tried_at=time.time() - 301)
    recovery.works = True
    assert plugin._retry_round() is False and _marker()["job_name"]


def test_failed_scheduling_leaves_an_older_job_in_charge(env, events, monkeypatch):
    _due_marker()
    monkeypatch.setattr(plugin, "schedule_resume_job", lambda **kw: None)
    _halt_turn()
    assert "unscheduled" not in _marker() and _run() == "hop"


def test_old_one_shot_does_not_claim_an_unscheduled_session(recovery, events):
    assert _run(job_name=None) == "obsolete" and events == []
    assert _marker()["unscheduled"]


def test_missing_scheduler_is_noted(env, monkeypatch):
    job = ScheduledJob("j", "n", datetime.now(timezone.utc) + timedelta(hours=1), scheduler_missing=True)
    monkeypatch.setattr(plugin, "schedule_resume_job", lambda **kw: job)
    _halt_turn()
    assert _marker()["scheduler_missing"] is True
    plugin.on_post_api_request(session_id="sess-1", provider="openai-codex")
    monkeypatch.setattr(plugin, "schedule_resume_job", lambda **kw: job._replace(scheduler_missing=False))
    _halt_turn()
    assert "scheduler_missing" not in _marker()


# --- notifications --------------------------------------------------------------------


def _note(env):
    """The only notification: (what, text, in background?)."""
    (target, title, body, background), = env["notes"]
    assert target == "desktop" and title.startswith("Hermes: ")
    return title[len("Hermes: "):], body, background


def _clock(epoch):
    return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M")


def test_waiting_is_announced_once(env):
    _halt_turn()
    _halt_turn()
    what, body, background = _note(env)
    assert what == "session waiting" and background
    assert "openai-codex" in body and "sess-1" in body and _clock(plugin._iso_epoch(_marker()["fire_at"])) in body
    assert "scheduler" not in body


def test_waiting_names_a_missing_scheduler(env, monkeypatch):
    job = ScheduledJob("j", "n", datetime.now(timezone.utc) + timedelta(hours=1), scheduler_missing=True)
    monkeypatch.setattr(plugin, "schedule_resume_job", lambda **kw: job)
    _halt_turn()
    assert "hermes gateway install" in _note(env)[1]


def test_failed_scheduling_is_announced_once_then_the_recovery(recovery, env, monkeypatch):
    what, body, background = _note(env)  # from the fixture's halt
    assert what == "resume not scheduled yet" and "hermes --resume sess-1" in body and background
    recovery.works = False
    _halt_turn()
    _other_session_calls(monkeypatch)
    assert len(env["notes"]) == 1
    _change_marker(tried_at=time.time() - 301)
    recovery.works = True
    _other_session_calls(monkeypatch)
    assert [title for _, title, _, _ in env["notes"]][1:] == ["Hermes: session waiting"]


def test_wait_beyond_the_maximum_is_announced(env):
    _set_max_wait(env, 48)
    _halt_reopening_in(env, 7 * 24)
    what, body, background = _note(env)
    assert what == "session not resumed" and "48 hours" in body and "hermes --resume sess-1" in body and background


def test_failover_is_not_announced(env):
    _open_a_route(env)
    _halt_turn()
    assert env["notes"] == []


def test_successful_resume_is_announced_from_the_job(env, attempt):
    attempt.code = 0
    assert _run_at(0) == "resumed"
    what, body, background = _note(env)
    assert what == "session resumed" and "sess-1" in body and not background


def test_only_the_last_failed_attempt_is_announced(env, attempt):
    assert _run_at(0) == _run_at(1) == "resume_failed" and env["notes"] == []
    assert _run_at(2) == "resume_failed"
    what, body, _ = _note(env)
    assert what == "session not resumed" and "3" in body and "hermes --resume sess-1" in body


@pytest.mark.parametrize("marker, outcome, text", [
    ({"attempts": 3}, "gave_up", "3 automatic attempts"),
    ({"scheduled_at": "2020-01-01T00:00:00+00:00"}, "expired", "744 hours")])
def test_giving_up_and_expiring_are_announced(env, events, marker, outcome, text):
    _due_marker(**marker)
    assert _run() == outcome
    what, body, background = _note(env)
    assert what == "session not resumed" and text in body and "hermes --resume sess-1" in body and not background


@pytest.mark.parametrize("marker, outcome", [
    ({}, "hop"), ({"resumed_at": "2026-01-01T00:00:00+00:00"}, "obsolete"), ({"job_name": "newer"}, "obsolete"),
    ({"fire_at": "2999-01-01T00:00:00+00:00"}, "early"),
    ({"attempts": 1, "attempt_started_at": "now"}, "busy")])
def test_quiet_outcomes(env, events, marker, outcome):
    if marker.get("attempt_started_at"):
        marker = {**marker, "attempt_started_at": datetime.now(timezone.utc).isoformat()}
    _due_marker(**marker)
    assert _run() == outcome and env["notes"] == []


def test_halt_during_an_attempt_announces_only_the_new_wait(env, attempt):
    def halt():
        env["config"]["fallback_providers"] = []
        _halt_turn()

    attempt.code, attempt.during = 0, halt
    _run_at(0)
    assert _note(env)[0] == "session waiting"


@pytest.mark.parametrize("code, title", [(0, "Hermes: session resumed"), (1, "Hermes: session not resumed")])
def test_old_one_shot_result_is_announced(env, events, monkeypatch, code, title):
    monkeypatch.setattr(plugin, "_launch_resume", lambda sid, prompt: code)
    _open_a_route(env)
    _due_marker(job_name=None)
    _run(job_name=None)
    assert [note[1] for note in env["notes"]] == [title]


def test_notify_setting_reaches_the_sender(env):
    env["config"]["plugins"] = {"entries": {"hermes-autoretry-limit": {"settings": {"notify": "telegram"}}}}
    _halt_turn()
    assert env["notes"][0][0] == "telegram"


def test_failing_notification_changes_nothing(env, attempt, monkeypatch, caplog):
    def broken(*_note):
        raise RuntimeError("boom")

    monkeypatch.setattr(plugin.notify, "send", broken)
    attempt.code = 0
    assert _run_at(0) == "resumed" and _marker() is None and attempt.events == [("retire", "name-0")]
    monkeypatch.setattr(plugin.notify, "send_in_background", broken)
    env["config"]["fallback_providers"] = []
    _halt_turn()
    assert _marker()["job_name"] and "boom" in caplog.text


# --- several sessions stopped by one limit --------------------------------------------


def _fire_at(session_id):
    return datetime.fromisoformat(state.read_marker(plugin._STATE_DIR, session_id)["fire_at"])


def test_sessions_stopped_together_resume_five_minutes_apart(env):
    reset = datetime(2100, 1, 1, 3, 0, tzinfo=timezone.utc)
    _set_max_wait(env, 0)
    env["windows"]["openai-codex"] = [Window("Session", 100.0, reset.timestamp())]
    for sid in ("first", "second", "third"):
        _halt_turn(session_id=sid)
    assert [_fire_at(sid).strftime("%H:%M") for sid in ("first", "second", "third")] == ["03:01", "03:06", "03:11"]
    marker = state.read_marker(plugin._STATE_DIR, "third")
    assert datetime.fromisoformat(marker["reset_at"]) == reset  # the reset itself is unchanged


def test_later_session_waits_if_the_first_used_up_the_window(env, attempt):
    first = {"session_id": "first", "provider": "openai-codex", "job_name": "name-first",
             "fire_at": _marker()["fire_at"]}
    state.write_marker(plugin._STATE_DIR, "first", first)
    env["config"]["fallback_providers"] = []
    env["windows"]["openai-codex"] = [Window("Session", 0.0, time.time() + 5 * H)]
    attempt.code = 0
    assert plugin.run_scheduled_resume("first", job_name="name-first") == "resumed"
    env["windows"]["openai-codex"] = [Window("Session", 100.0, time.time() + 5 * H)]
    assert _run() == "hop" and "attempts" not in _marker() and len(attempt.prompts) == 1


def test_recovered_and_converted_jobs_are_spaced_too(env, events, monkeypatch):
    soon = datetime.now(timezone.utc) + timedelta(minutes=30)
    other = fire_time(soon)
    state.write_marker(plugin._STATE_DIR, "other", {"session_id": "other", "job_name": "o", "fire_at": other.isoformat()})
    state.write_marker(plugin._STATE_DIR, "late", {"session_id": "late", "provider": "zai", "unscheduled": True,
                                                   "reset_at": soon.isoformat()})
    plugin._schedule_unscheduled(["late"])
    assert _fire_at("late") == other + timedelta(minutes=5)
    now = (soon - timedelta(hours=1)).timestamp()
    _due_marker(job_name=None)
    assert plugin._adopt_one_shot("sess-1", now) == "hop" and _fire_at("sess-1") == other + timedelta(minutes=10)


def test_spacing_fails_open(env, monkeypatch, caplog):
    monkeypatch.setattr(state, "reserve_slot", lambda *a, **k: 1 / 0)
    _halt_turn()
    (_, resume_at), = env["scheduled"]
    assert _fire_at("sess-1") == fire_time(resume_at) and "spacing resumes failed" in caplog.text


# --- removing old jobs ----------------------------------------------------------------


@pytest.fixture
def cleanup(env, monkeypatch):
    """Two jobs that retired 8 days ago. ``cleanup.removed`` collects removals."""
    ns = SimpleNamespace(removed=[], works=True)
    monkeypatch.setattr(plugin, "remove_job", lambda name: ns.removed.append(name) or ns.works)
    for name in ("old-1", "old-2"):
        state.record_retired(plugin._STATE_DIR, name, now=time.time() - 8 * 24 * H)
    return ns


def _recorded():
    return state.removable_jobs(plugin._STATE_DIR, min_age=0, limit=99)


def test_retiring_is_recorded_and_clears_old_jobs(cleanup, events):
    assert _run() == "obsolete"
    assert cleanup.removed == ["old-1", "old-2"] and _recorded() == ["name-0"]


def test_failed_retirement_is_not_recorded(cleanup, events, monkeypatch):
    monkeypatch.setattr(plugin, "retire_job", lambda name: False)
    assert _run() == "obsolete" and "name-0" not in _recorded()


def test_failed_removal_is_tried_again_next_time(cleanup, events):
    cleanup.works = False
    assert _run() == "obsolete" and _recorded() == ["old-1", "old-2", "name-0"]
    cleanup.works = True
    assert _run() == "obsolete" and _recorded() == ["name-0"]


def test_cleanup_comes_after_the_resumed_session(cleanup, attempt):
    attempt.code = 0
    attempt.during = lambda: cleanup.removed.append("session still running")
    assert _run() == "resumed" and cleanup.removed == ["session still running", "old-1", "old-2"]


@pytest.mark.parametrize("marker, outcome", [({}, "hop"), ({"fire_at": "2999-01-01T00:00:00+00:00"}, "early")])
def test_waiting_runs_do_not_clean_up(cleanup, events, marker, outcome):
    _due_marker(**marker)
    assert _run() == outcome and cleanup.removed == []


def test_broken_cleanup_leaves_the_outcome_alone(cleanup, attempt, monkeypatch, caplog):
    attempt.code = 0
    monkeypatch.setattr(plugin, "remove_job", lambda name: 1 / 0)
    assert _run() == "resumed" and "removing old jobs failed" in caplog.text
    _due_marker()
    monkeypatch.setattr(state, "record_retired", lambda *a: 1 / 0)
    assert _run() == "resumed" and "recording a retired job failed" in caplog.text


def test_old_one_shots_are_never_recorded(cleanup, events):
    assert _run(job_name=None) == "obsolete" and None not in _recorded() and "None" not in _recorded()


# --- fallbacks that do not take over ----------------------------------------------------

COPILOT, CUSTOM = {"provider": "copilot", "model": "gpt-5"}, {"provider": "custom", "model": "m"}
ZAI = {"provider": "zai", "model": "glm-4.6"}


def _end_turn(sid="sess-1", turn_id="t1", failed=True, interrupted=False):
    plugin.on_session_end(session_id=sid, turn_id=turn_id, failed=failed, interrupted=interrupted, completed=not failed)


def _reopens_at_halted_provider(env):
    (_, resume_at), = env["scheduled"]
    return abs(resume_at.timestamp() - env["windows"]["openai-codex"][0].reset_epoch) < 1


@pytest.mark.parametrize("rejected", [False, True])
def test_failed_switch_schedules_a_resume(env, rejected):
    env["config"]["fallback_providers"] = [COPILOT]
    _halt_turn()
    assert env["scheduled"] == [] and _marker() is None  # left to Hermes
    if rejected:  # it was reached, but answered 401
        plugin.on_api_request_error(provider="copilot", session_id="sess-1", reason="auth", turn_id="t1")
    _end_turn()
    assert _reopens_at_halted_provider(env)
    assert _marker()["skip_routes"] == [["copilot", "gpt-5"]] and _marker()["platform"] == "cli"
    what, body, background = _note(env)
    assert what == "session waiting" and "did not work: copilot." in body and background


def test_no_resume_if_a_fallback_answers(env):
    env["config"]["fallback_providers"] = [COPILOT, CUSTOM]
    _halt_turn()
    plugin.on_post_api_request(session_id="sess-1", provider="custom", turn_id="t1")
    _end_turn(failed=True)  # fails later, for another reason
    assert env["scheduled"] == [] and env["notes"] == [] and plugin._LEFT_TO_HERMES == {}


@pytest.mark.parametrize("end", [{"failed": False}, {"interrupted": True}, {"turn_id": "t2"}, {"sid": "other"}])
def test_no_resume_for_other_ends(env, end):
    env["config"]["fallback_providers"] = [COPILOT]
    _halt_turn()
    _end_turn(**end)
    assert env["scheduled"] == []


def test_turn_without_a_halt_is_ignored(env):
    _end_turn()
    assert env["scheduled"] == []


def test_already_scheduled_halt_is_not_scheduled_twice(env):
    _halt_turn()
    _end_turn()
    assert len(env["scheduled"]) == 1 and "skip_routes" not in _marker()


def test_fallback_passed_over_before_another_limit(env):
    """codex halts, copilot is not set up, zai is reached and halts too."""
    env["config"]["fallback_providers"] = [COPILOT, ZAI]
    _halt_turn()
    env["windows"]["zai"] = [Window("5-hour", 100.0, time.time() + H)]
    _halt_turn(provider="zai")
    (_, resume_at), = env["scheduled"]
    assert abs(resume_at.timestamp() - time.time() - H) < 5  # not "copilot is open: in 2 minutes"
    assert _marker()["skip_routes"] == [["copilot", "gpt-5"]]


def test_all_failed_fallbacks_of_a_turn_are_collected(env):
    """codex halts, copilot is not set up, zai halts, custom does not work either."""
    env["config"]["fallback_providers"] = [COPILOT, ZAI, CUSTOM]
    _halt_turn()
    env["windows"]["zai"] = [Window("5-hour", 100.0, time.time() + H)]
    _halt_turn(provider="zai")
    assert env["scheduled"] == []
    _end_turn()
    (_, resume_at), = env["scheduled"]
    assert abs(resume_at.timestamp() - time.time() - H) < 5
    assert _marker()["skip_routes"] == [["copilot", "gpt-5"], ["custom", "m"]]  # zai reopens: not broken


def test_a_new_turn_considers_all_fallbacks_again(env):
    env["config"]["fallback_providers"] = [COPILOT, ZAI]
    _halt_turn()
    env["windows"]["zai"] = [Window("5-hour", 100.0, time.time() + H)]
    _halt_turn(provider="zai", turn_id="t2")  # another turn, already running on zai
    (_, resume_at), = env["scheduled"]
    assert resume_at.timestamp() - time.time() < 130 and "skip_routes" not in _marker()


def test_job_waits_for_the_halted_provider_not_the_broken_fallback(env, attempt):
    env["config"]["fallback_providers"] = [COPILOT]
    _due_marker(skip_routes=[["copilot", "gpt-5"]])
    assert [_run(), _run()] == ["hop", "hop"] and "attempts" not in _marker() and attempt.prompts == []
    env["windows"]["openai-codex"] = []
    attempt.code = 0
    assert _run() == "resumed"


def test_job_still_uses_other_models_and_fallbacks(env, attempt):
    env["config"]["fallback_providers"] = [COPILOT, CUSTOM]
    attempt.code = 0
    _due_marker(skip_routes=[["copilot", "gpt-5"]])
    assert _run() == "resumed"


@pytest.mark.parametrize("value", [None, "x", 5, [1, ["a"], ["a", "b", "c"]]])
def test_corrupt_skip_routes_are_ignored(env, attempt, value):
    attempt.code = 0
    _due_marker(skip_routes=value)
    assert _run() == "resumed"


def test_skipped_fallbacks_survive_a_later_scheduling(recovery, env, monkeypatch):
    _change_marker(skip_routes=[["copilot", "gpt-5"]])
    _other_session_calls(monkeypatch)
    assert _marker()["job_name"] and _marker()["skip_routes"] == [["copilot", "gpt-5"]]
    assert "did not work: copilot." in env["notes"][-1][2]


def test_failed_switch_respects_the_maximum_wait(env):
    _set_max_wait(env, 1)
    env["config"]["fallback_providers"] = [COPILOT]
    _halt_turn()
    _end_turn()
    assert env["scheduled"] == [] and _note(env)[0] == "session not resumed"


def test_session_end_fails_open(env, monkeypatch, caplog):
    env["config"]["fallback_providers"] = [COPILOT]
    _halt_turn()
    monkeypatch.setattr(plugin, "_plan", lambda *a, **k: 1 / 0)
    _end_turn()
    assert "on_session_end failed" in caplog.text
