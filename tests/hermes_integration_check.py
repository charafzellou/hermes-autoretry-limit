"""Real-Hermes check. Run with Hermes's interpreter, NOT pytest:

    "$LOCALAPPDATA/hermes/hermes-agent/venv/Scripts/python.exe" tests/hermes_integration_check.py

Feeds synthetic provider errors through the INSTALLED Hermes error classifier with
this plugin's transform hook wired in, and asserts Hermes would fail fast AND try
the fallback chain for usage-window halts, while a plain throttle keeps Hermes's
normal retries. Then prints the provider routes the plugin reads from YOUR real
config.yaml. No network: usage lookups are stubbed.
"""
import importlib.util
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(os.environ["LOCALAPPDATA"]) / "hermes" / "hermes-agent"))

_spec = importlib.util.spec_from_file_location(
    "autoresume_plugin", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
plugin = importlib.util.module_from_spec(_spec)
sys.modules["autoresume_plugin"] = plugin
_spec.loader.exec_module(plugin)

import hermes_cli.plugins as hermes_plugins  # noqa: E402
from agent.error_classifier import RETRYABLE_CLIENT_REASONS, classify_api_error  # noqa: E402


def _invoke_hook(name, **kwargs):
    if name == "transform_api_error_classification":
        return [plugin.on_transform_api_error_classification(**kwargs)]
    return []


hermes_plugins.invoke_hook = _invoke_hook  # get_plugin_error_classification looks this up at call time


class FakeAPIError(Exception):
    def __init__(self, message, status_code, body):
        super().__init__(message)
        self.status_code, self.body = status_code, body


def would_fail_fast(c):  # mirrors is_client_error in agent/turn_api_error.py
    return (not c.retryable) and (not c.should_compress) and c.reason not in RETRYABLE_CLIENT_REASONS


exhausted = [plugin.limits.Window("Session", 100.0, time.time() + 3 * 3600)]
healthy = [plugin.limits.Window("Session", 15.0, time.time() + 3 * 3600)]
CASES = [  # provider, model, status, message, body, windows, expect usage-halt fail-fast + fallback
    ("anthropic", "claude-opus-4-1", 429, "Error code: 429 - rate_limit_error",
     {"type": "error", "error": {"type": "rate_limit_error", "message": "This request would exceed your account's rate limit."}},
     exhausted, True),
    ("openai-codex", "gpt-5-codex", 429, "usage_limit_reached",
     {"error": {"type": "usage_limit_reached", "message": "The usage limit has been reached", "resets_in_seconds": 7200}},
     exhausted, True),
    ("zai", "glm-4.6", 429, "Error code: 429 - Usage limit reached for 5 hour.",
     {"error": {"code": "1308", "message": "Usage limit reached for 5 hour. Your limit will reset at 2026-10-04 03:00:00"}},
     [], True),
    ("copilot", "gpt-5", 402, 'Error code: 402 - {"error":{"message":"You have no quota","code":"quota_exceeded"}}',
     {"error": {"message": "You have no quota", "code": "quota_exceeded"}},
     [], True),
    ("anthropic", "claude-opus-4-1", 429, "rate_limit_error: per-minute rate limit",
     {"type": "error", "error": {"type": "rate_limit_error", "message": "Number of requests has exceeded your per-minute rate limit"}},
     healthy, False),
]

for provider, model, status, message, body, windows, expected in CASES:
    plugin.limits._CACHE.clear()
    plugin.limits.fetch_windows_cached = lambda p, w=windows: w
    c = classify_api_error(FakeAPIError(message, status, body), provider=provider, model=model)
    got = would_fail_fast(c) and c.should_fallback
    print(f"{provider:13} fail_fast+fallback={got!s:5} reason={c.reason.value:10} msg={c.message[:60]!r}")
    assert got is expected, (provider, c)

# --- Copilot monthly bench against Hermes's REAL fallback-skip function -----------
import inspect  # noqa: E402
import tempfile  # noqa: E402
import types  # noqa: E402

from agent import chat_completion_helpers as cch  # noqa: E402

plugin._STATE_DIR = Path(tempfile.mkdtemp(prefix="autoretry-check-"))
assert plugin._ensure_fallback_skip(), "could not wrap Hermes's fallback skip"
assert getattr(cch._should_skip_fallback_candidate, "_autoretry_monthly_skip", False)
params = list(inspect.signature(cch._should_skip_fallback_candidate.__wrapped__).parameters)
assert params[:4] == ["agent", "fb", "fb_key", "fb_provider"], f"Hermes signature drifted: {params}"
plugin.state.record_provider_halt(plugin._STATE_DIR, "copilot",
                                  plugin.limits.next_month_start_epoch(time.time()))
assert cch._should_skip_fallback_candidate(
    types.SimpleNamespace(), {"provider": "copilot", "model": "gpt-5"},
    ("copilot", "gpt-5", ""), "copilot", "gpt-5", set()) is True
print("copilot monthly bench: Hermes fallback walk skips it until",
      time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(plugin.limits.next_month_start_epoch(time.time()))))

routes = plugin._routes()
print("routes from your config.yaml (primary first):")
for r in routes:
    print(f"  {r.provider}/{r.model}  (plugin key: {r.key})")
assert routes, "config.yaml has no model.provider/model.default"
import shutil  # noqa: E402

shutil.rmtree(plugin._STATE_DIR, ignore_errors=True)  # temp bench state from the copilot check
print("INTEGRATION OK")
