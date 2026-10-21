import json
import time
from datetime import datetime, timedelta, timezone

import pytest

import autoresume_plugin as plugin
from autoresume_plugin import state
from autoresume_plugin.limits import Window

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
        return f"job-{len(scheduled)}"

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
    assert marker["mode"] == "wait" and "fire_at" in marker


def test_reschedules_after_stale_marker(env):
    _halt_turn()
    marker = _marker()
    marker["reset_at"] = "2000-01-01T00:00:00+00:00"  # earlier resume already fired
    state.write_marker(plugin._STATE_DIR, "sess-1", marker)
    _halt_turn()
    assert len(env["scheduled"]) == 2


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


def test_register_registers_hooks():
    seen = []

    class Ctx:
        def register_hook(self, name, cb):
            seen.append(name)

    plugin.register(Ctx())
    assert seen == ["transform_api_error_classification", "api_request_error", "post_api_request"]


def test_successful_call_clears_pending_resume(env):
    _halt_turn()
    assert _marker() is not None
    plugin.on_post_api_request(session_id="sess-1", provider="zai")
    assert _marker() is None


def test_successful_call_without_marker_is_noop(env):
    plugin.on_post_api_request(session_id="nobody", provider="zai")
    plugin.on_post_api_request(session_id=None)


def _due_marker(**extra):
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    marker = {"session_id": "sess-1", "provider": "openai-codex", "mode": "wait",
              "reset_at": past.isoformat(), "fire_at": past.isoformat(), "job_id": "job-0"}
    marker.update(extra)
    state.write_marker(plugin._STATE_DIR, "sess-1", marker)


@pytest.fixture
def launches(monkeypatch):
    calls = []
    monkeypatch.setattr(plugin, "_launch_resume", lambda sid: calls.append(sid) or 0)
    return calls


def test_resume_obsolete_without_marker(env, launches):
    assert plugin.run_scheduled_resume("sess-1") == "obsolete" and launches == []


def test_resume_obsolete_when_already_resumed(env, launches):
    _due_marker(resumed_at="2026-01-01T00:00:00+00:00")
    assert plugin.run_scheduled_resume("sess-1") == "obsolete" and launches == []


def test_resume_early_when_superseded(env, launches):
    _due_marker(fire_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat())
    assert plugin.run_scheduled_resume("sess-1") == "early" and launches == []


def test_resume_hops_when_every_route_closed(env, launches):
    _due_marker()
    assert plugin.run_scheduled_resume("sess-1") == "hop" and launches == []
    (_, hop_at), = env["scheduled"]
    assert abs(hop_at.timestamp() - (time.time() + plugin.HOP_MINUTES * 60)) < 5
    marker = _marker()
    assert marker["job_id"] == "job-1" and plugin._iso_epoch(marker["fire_at"]) > time.time()


def test_resume_launches_when_any_route_open(env, launches):
    env["config"]["fallback_providers"] = [{"provider": "copilot", "model": "gpt-5"}]  # unknown usage = open
    _due_marker()
    assert plugin.run_scheduled_resume("sess-1") == "resumed"
    assert launches == ["sess-1"] and _marker()["resumed_at"]
    assert plugin.run_scheduled_resume("sess-1") == "obsolete"  # a duplicate job never double-resumes
