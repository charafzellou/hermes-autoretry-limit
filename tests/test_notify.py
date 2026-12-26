import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

import autoresume_plugin as plugin

# The plugin's own module, whichever way __init__.py loaded it; test_hooks replaces its senders.
notify = plugin.notify

TITLE, BODY = 'Hermes: "waiting" $(id)', "it's <b>50%</b> & `x`; \\ $env:PATH \u2603 'end"


@pytest.fixture
def ran(monkeypatch):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(notify.subprocess, "run", run)
    return calls


@pytest.mark.parametrize("value, target", [
    (None, "desktop"), (True, "desktop"), ("Desktop", "desktop"), (" desktop ", "desktop"),
    (False, "off"), ("off", "off"), ("OFF", "off"),
    ("telegram", "telegram"), ("discord:#Ops", "discord:#Ops"), ("telegram:-100:5", "telegram:-100:5")])
def test_target_setting(value, target, caplog):
    assert notify.parse_target(value) == target and not caplog.records


@pytest.mark.parametrize("value", ["", "  ", 5, [], {}])
def test_invalid_target_falls_back_to_the_desktop(value, caplog):
    assert notify.parse_target(value) == "desktop" and "not a target" in caplog.text


def test_text_is_passed_as_arguments_on_macos_and_linux():
    mac, extra = notify.build_command("desktop", TITLE, BODY, platform="darwin")
    assert mac[0] == "osascript" and mac[-2:] == [TITLE, BODY] and extra == {}
    assert not any("waiting" in part for part in mac[:-2])
    linux, extra = notify.build_command("desktop", TITLE, BODY, platform="linux")
    assert linux == ["notify-send", "--app-name=Hermes", "--", TITLE, BODY] and extra == {}


def test_text_is_passed_as_environment_on_windows():
    command, extra = notify.build_command("desktop", TITLE, BODY, platform="win32")
    assert command[0] == "powershell.exe" and extra == {"AUTORETRY_TITLE": TITLE, "AUTORETRY_BODY": BODY}
    assert not any("waiting" in part or "50%" in part for part in command)


@pytest.mark.parametrize("platform", ["darwin", "win32", "linux"])
def test_messaging_target_uses_hermes_send(platform):
    command, extra = notify.build_command("telegram:-100:5", TITLE, BODY, platform=platform)
    assert command == ["hermes", "send", "--to=telegram:-100:5", "--", f"{TITLE}\n{BODY}"] and extra == {}


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows PowerShell")
def test_windows_script_builds_the_toast():
    """Everything but showing it, with the real PowerShell."""
    command, extra = notify.build_command("desktop", TITLE, BODY)
    script = notify._WINDOWS_BUILD + """
[Console]::OutputEncoding = [Text.Encoding]::UTF8
[Console]::Write($text.Item(0).InnerText + '|' + $text.Item(1).InnerText)
"""
    result = subprocess.run([*command[:-1], script], env={**notify.os.environ, **extra},
                            capture_output=True, timeout=60)
    assert result.stdout.decode("utf-8-sig") == f"{TITLE}|{BODY}", result.stderr


@pytest.mark.skipif(sys.platform != "darwin", reason="needs osascript")
def test_macos_script_receives_the_text_unchanged():
    script = [part.replace("display notification (item 2 of argv) with title (item 1 of argv)",
                           "return (item 1 of argv) & \"|\" & (item 2 of argv)") for part in notify._MACOS_SCRIPT]
    result = subprocess.run(["osascript", *script, TITLE, BODY], capture_output=True, text=True, timeout=60)
    assert result.stdout.rstrip("\n") == f"{TITLE}|{BODY}", result.stderr


def test_send_has_a_time_limit_and_keeps_the_environment(ran, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", "/somewhere")
    assert notify.send("desktop", "t", "b") is True
    (_, kwargs), = ran
    assert kwargs["timeout"] == 10 and kwargs["env"]["HERMES_HOME"] == "/somewhere"


def test_off_sends_nothing(ran):
    assert notify.send("off", "t", "b") is False
    notify.send_in_background("off", "t", "b")
    assert ran == []


@pytest.mark.parametrize("failure", [FileNotFoundError("notify-send"), subprocess.TimeoutExpired("x", 10),
                                     SimpleNamespace(returncode=1, stdout="", stderr="no display"),
                                     SimpleNamespace(returncode=1, stdout="not configured", stderr="")])
def test_failures_are_logged_not_raised(monkeypatch, caplog, failure):
    def run(*_args, **_kwargs):
        if isinstance(failure, Exception):
            raise failure
        return failure

    monkeypatch.setattr(notify.subprocess, "run", run)
    assert notify.send("desktop", "t", "b") is False
    assert "notification to desktop failed: " in caplog.text
    assert not caplog.text.rstrip().endswith("failed:")


def test_background_sending_does_not_wait(monkeypatch):
    release, sent = threading.Event(), threading.Event()

    def slow(*_note):
        release.wait(10)
        sent.set()

    monkeypatch.setattr(notify, "send", slow)
    notify.send_in_background("desktop", "t", "b")
    assert not sent.is_set()
    release.set()
    assert sent.wait(10)
