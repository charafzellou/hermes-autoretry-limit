import sys
import time
import types

import pytest

import autoresume_plugin as plugin
from autoresume_plugin import state


@pytest.fixture
def state_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin, "_STATE_DIR", tmp_path / "state")
    return tmp_path / "state"


@pytest.fixture
def fake_hermes(monkeypatch):
    """A stand-in for agent.chat_completion_helpers with Hermes's real signature."""
    calls = []

    def _should_skip_fallback_candidate(agent, fb, fb_key, fb_provider, fb_model, unavailable):
        calls.append(fb_provider)
        return False

    cch = types.ModuleType("agent.chat_completion_helpers")
    cch._should_skip_fallback_candidate = _should_skip_fallback_candidate
    pkg = types.ModuleType("agent")
    pkg.chat_completion_helpers = cch
    monkeypatch.setitem(sys.modules, "agent", pkg)
    monkeypatch.setitem(sys.modules, "agent.chat_completion_helpers", cch)
    monkeypatch.setattr(plugin, "_FALLBACK_SKIP_INSTALLED", False)
    return cch, calls


def _walk(cch, provider):
    """Call the skip check exactly the way try_activate_fallback does (positional)."""
    return cch._should_skip_fallback_candidate(object(), {"provider": provider, "model": "m"},
                                               (provider, "m", ""), provider, "m", set())


def test_benched_copilot_is_skipped_without_reaching_hermes(state_dir, fake_hermes):
    cch, calls = fake_hermes
    assert plugin._ensure_fallback_skip() is True
    assert _walk(cch, "copilot") is False and calls == ["copilot"]  # not benched: Hermes decides
    state.record_provider_halt(state_dir, "copilot", time.time() + 3600)
    assert _walk(cch, "copilot") is True
    assert _walk(cch, "github-copilot") is True                     # alias of the same subscription
    assert calls == ["copilot"]                                     # Hermes's own check never ran


def test_expired_bench_lets_copilot_be_tried_again(state_dir, fake_hermes):
    cch, calls = fake_hermes
    plugin._ensure_fallback_skip()
    state.record_provider_halt(state_dir, "copilot", time.time() - 1)  # month already rolled over
    assert _walk(cch, "copilot") is False and calls == ["copilot"]


def test_non_monthly_providers_are_left_to_hermes(state_dir, fake_hermes):
    cch, calls = fake_hermes
    plugin._ensure_fallback_skip()
    state.record_provider_halt(state_dir, "openai-codex", time.time() + 3600)
    assert _walk(cch, "openai-codex") is False and calls == ["openai-codex"]


def test_wrapper_installs_once(state_dir, fake_hermes, monkeypatch):
    cch, _ = fake_hermes
    plugin._ensure_fallback_skip()
    first = cch._should_skip_fallback_candidate
    monkeypatch.setattr(plugin, "_FALLBACK_SKIP_INSTALLED", False)  # e.g. plugin module reloaded
    plugin._ensure_fallback_skip()
    assert cch._should_skip_fallback_candidate is first             # never double-wrapped


def test_fail_open_outside_hermes(state_dir, monkeypatch):
    monkeypatch.setitem(sys.modules, "agent", None)  # makes `from agent import ...` raise ImportError
    monkeypatch.setattr(plugin, "_FALLBACK_SKIP_INSTALLED", False)
    assert plugin._ensure_fallback_skip() is False


def test_fail_open_when_hermes_renamed_the_symbol(state_dir, fake_hermes):
    cch, _ = fake_hermes
    del cch._should_skip_fallback_candidate
    assert plugin._ensure_fallback_skip() is False


def _wrapped(cch):
    return getattr(cch._should_skip_fallback_candidate, "_autoretry_monthly_skip", False)


def test_transform_hook_installs_wrapper(state_dir, fake_hermes, monkeypatch):
    cch, _ = fake_hermes
    monkeypatch.setattr(plugin.limits, "fetch_windows_cached", lambda p: [])
    plugin.on_transform_api_error_classification(provider="openai-codex", model="gpt-5",
                                                 status_code=500, error_message="boom")
    assert _wrapped(cch)


def test_post_api_request_hook_installs_wrapper(state_dir, fake_hermes):
    cch, _ = fake_hermes
    plugin.on_post_api_request(session_id="s", provider="zai")
    assert _wrapped(cch)


def test_successful_copilot_call_lifts_the_bench(state_dir, fake_hermes):
    cch, calls = fake_hermes
    state.record_provider_halt(state_dir, "copilot", time.time() + 3600)
    plugin.on_post_api_request(session_id="s", provider="github-copilot", started_at=time.time() + 1)
    assert _walk(cch, "copilot") is False and calls == ["copilot"]
