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
    plugin._PENDING.clear()

    def fake_schedule(*, session_id, resume_at):
        scheduled.append((session_id, resume_at))
        n = len(scheduled)
        return ScheduledJob(f"job-{n}", f"name-{n}", fire_time(resume_at))

    monkeypatch.setattr(plugin, "schedule_resume_job", fake_schedule)
    windows = {"openai-codex": [Window("Session", 100.0, time.time() + 3 * H)]}
    monkeypatch.setattr(plugin.limits, "fetch_windows_cached", lambda p: windows.get(p, []))
    config = {"model": {"provider": "openai-codex", "default": "gpt-5"}}
    monkeypatch.setattr(plugin, "_load_hermes_config", lambda: config)
    return {"scheduled": scheduled, "windows": windows, "config": config}


def _halt_turn(session_id="sess-1", provider="openai-codex"):
    """Simulate Hermes for one failed attempt: classifier transform, then observer."""
    verdict = plugin.on_transform_api_error_classification(
        provider=provider, model="gpt-5", status_code=429, error_message="usage_limit_reached")
    plugin.on_api_request_error(provider=provider, session_id=session_id,
                                reason=(verdict or {}).get("reason", "rate_limit"), platform="cli")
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


def test_failed_scheduling_writes_no_marker(env, monkeypatch):
    monkeypatch.setattr(plugin, "schedule_resume_job", lambda **kw: None)
    _halt_turn()
    assert _marker() is None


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

    plugin.register(Ctx())
    assert seen == ["transform_api_error_classification", "api_request_error", "pre_llm_call",
                    "post_api_request"]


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
