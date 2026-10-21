from autoresume_plugin import state

NOW = 1_800_000_000.0


def test_marker_roundtrip_and_delete(tmp_path):
    assert state.read_marker(tmp_path, "s1") is None
    state.write_marker(tmp_path / "sub", "s1", {"mode": "wait"})
    assert state.read_marker(tmp_path / "sub", "s1") == {"mode": "wait"}
    assert state.delete_marker(tmp_path / "sub", "s1") is True
    assert state.delete_marker(tmp_path / "sub", "s1") is False


def test_corrupt_marker_reads_as_none(tmp_path):
    state.marker_path(tmp_path, "s1").write_text("{nope", encoding="utf-8")
    assert state.read_marker(tmp_path, "s1") is None


def test_marker_path_strips_unsafe_chars(tmp_path):
    assert state.marker_path(tmp_path, "../a b").name == "ab.json"
    assert state.marker_path(tmp_path, "///").name == "unknown.json"


def test_provider_halts_keep_latest_and_drop_expired(tmp_path):
    state.record_provider_halt(tmp_path, "copilot", NOW + 100, now=NOW)
    state.record_provider_halt(tmp_path, "copilot", NOW + 50, now=NOW)   # earlier: ignored
    state.record_provider_halt(tmp_path, "zai", NOW + 10, now=NOW)
    assert state.provider_halts(tmp_path, now=NOW) == {"copilot": NOW + 100, "zai": NOW + 10}
    assert state.provider_halts(tmp_path, now=NOW + 20) == {"copilot": NOW + 100}


def test_provider_halts_missing_or_corrupt_file(tmp_path):
    assert state.provider_halts(tmp_path, now=NOW) == {}
    (tmp_path / "provider_halts.json").write_text("[1,2]", encoding="utf-8")
    assert state.provider_halts(tmp_path, now=NOW) == {}
