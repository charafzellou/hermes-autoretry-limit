"""hermes-autoretry-limit — notifications (self-contained: no sibling imports).

Text always travels as data (arguments or environment variables), never as part of a
script, so nothing in it can be executed.
"""

from __future__ import annotations

import contextvars
import logging
import os
import subprocess
import sys
import threading
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("plugin.claude_usage_autoresume")

DESKTOP, OFF = "desktop", "off"
_TIMEOUT_SECONDS = 10

_MACOS_SCRIPT = ["-e", "on run argv",
                 "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
                 "-e", "end run"]
# Needs Windows PowerShell (powershell.exe): PowerShell 7 cannot load these classes. Windows
# only shows toasts of registered apps, hence the ID of Windows PowerShell itself.
_WINDOWS_BUILD = """
$ErrorActionPreference = 'Stop'
$manager = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$xml = $manager::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$text = $xml.GetElementsByTagName('text')
[void]$text.Item(0).AppendChild($xml.CreateTextNode($env:AUTORETRY_TITLE))
[void]$text.Item(1).AppendChild($xml.CreateTextNode($env:AUTORETRY_BODY))
"""
_WINDOWS_SHOW = """
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
$manager::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def parse_target(value: Any) -> str:
    """The ``notify`` setting: ``desktop``, ``off`` or a target for ``hermes send --to``.
    YAML reads a bare ``off`` as False."""
    if value is None or value is True:
        return DESKTOP
    if value is False:
        return OFF
    target = value.strip() if isinstance(value, str) else ""
    if not target:
        logger.warning("hermes-autoretry-limit: notify is %r, not a target; using %s", value, DESKTOP)
        return DESKTOP
    return target.lower() if target.lower() in (DESKTOP, OFF) else target


def build_command(target: str, title: str, body: str, *,
                  platform: Optional[str] = None) -> Tuple[List[str], Dict[str, str]]:
    """(argv, extra environment variables) that deliver one notification."""
    if target != DESKTOP:
        return ["hermes", "send", f"--to={target}", "--", f"{title}\n{body}"], {}
    platform = platform or sys.platform
    if platform == "darwin":
        return ["osascript", *_MACOS_SCRIPT, title, body], {}
    if platform == "win32":
        return (["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_BUILD + _WINDOWS_SHOW],
                {"AUTORETRY_TITLE": title, "AUTORETRY_BODY": body})
    return ["notify-send", "--app-name=Hermes", "--", title, body], {}


def send(target: str, title: str, body: str) -> bool:
    """Deliver now, within 10 seconds. A failure is logged, never raised."""
    if target == OFF:
        return False
    try:
        command, extra = build_command(target, title, body)
        result = subprocess.run(command, env={**os.environ, **extra}, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=_TIMEOUT_SECONDS,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as exc:
        logger.warning("hermes-autoretry-limit: notification to %s failed: %s", target, exc)
        return False
    if result.returncode != 0:
        logger.warning("hermes-autoretry-limit: notification to %s failed: %s", target,
                       (result.stderr.strip() or result.stdout.strip())[-500:])
    return result.returncode == 0


def send_in_background(target: str, title: str, body: str) -> None:
    """Same, without making a Hermes turn wait."""
    if target != OFF:
        threading.Thread(target=contextvars.copy_context().run, args=(send, target, title, body),
                         name="autoretry-notify", daemon=True).start()
