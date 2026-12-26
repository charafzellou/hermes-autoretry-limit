"""Read-only live probe: print each provider's usage windows and what the plugin
would pick as the resume time. Run with Hermes's interpreter:

    <Hermes's Python> tests/probe_usage.py anthropic openai-codex zai
"""
import sys
import time
from datetime import datetime
from pathlib import Path

from hermes_env import find_hermes, load_plugin

find_hermes()
plugin = load_plugin(Path(__file__).resolve().parent.parent)


def _fmt(epoch):
    return datetime.fromtimestamp(epoch).astimezone().isoformat(timespec="minutes") if epoch else "-"


for provider in sys.argv[1:] or ["anthropic", "openai-codex", "zai"]:
    try:
        windows = plugin.limits.fetch_windows(provider)
    except Exception as exc:  # show the real failure, unlike the cached wrapper
        print(f"{provider}: ERROR {type(exc).__name__}: {exc}")
        continue
    print(f"{provider}: {len(windows)} window(s)")
    for w in windows:
        print(f"   {w.label:16} used={w.used_percent!s:6} resets={_fmt(w.reset_epoch)}")
    print(f"   blocking reset -> {_fmt(plugin.limits.blocking_reset_epoch(windows, now=time.time()))}")
