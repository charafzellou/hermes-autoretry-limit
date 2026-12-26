import sys

import pytest

import hermes_env


@pytest.fixture
def no_hermes(tmp_path, monkeypatch):
    """This Python cannot import Hermes, and the user has no install."""
    monkeypatch.setattr(hermes_env.importlib.util, "find_spec", lambda _name: None)
    monkeypatch.setattr(hermes_env.Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    return tmp_path


def _install(home):
    source = home / "hermes-agent"
    source.mkdir(parents=True)
    (source / "hermes_constants.py").write_text("", encoding="utf-8")
    return str(source)


def test_importable_hermes_is_used_as_it_is(monkeypatch):
    monkeypatch.setattr(hermes_env.importlib.util, "find_spec", lambda _name: object())
    before = list(sys.path)
    hermes_env.find_hermes()
    assert sys.path == before


def test_windows_install_is_found(no_hermes, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(no_hermes / "local"))
    source = _install(no_hermes / "local" / "hermes")
    hermes_env.find_hermes()
    assert sys.path[0] == source


def test_home_install_is_found(no_hermes):
    source = _install(no_hermes / "home" / ".hermes")
    hermes_env.find_hermes()
    assert sys.path[0] == source


def test_missing_hermes_is_explained(no_hermes):
    with pytest.raises(SystemExit, match="Hermes's own Python"):
        hermes_env.find_hermes()
