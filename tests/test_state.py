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


def _clear(tmp_path, provider="zai", **kw):
    return state.clear_provider_halt(tmp_path, provider, now=NOW + 5, **kw)


def test_newer_call_clears_only_its_own_provider(tmp_path):
    state.record_provider_halt(tmp_path, "zai", NOW + 100, now=NOW)
    state.record_provider_halt(tmp_path, "copilot", NOW + 100, now=NOW)
    assert _clear(tmp_path, started_at=NOW + 1) is True
    assert state.provider_halts(tmp_path, now=NOW) == {"copilot": NOW + 100}


def test_older_or_undated_call_keeps_the_halt_and_writes_nothing(tmp_path):
    state.record_provider_halt(tmp_path, "zai", NOW + 100, now=NOW, request_id="r1")
    path = tmp_path / "provider_halts.json"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")  # a rewrite would drop this
    before = path.read_text(encoding="utf-8")
    assert _clear(tmp_path, started_at=NOW - 1, request_id="r0") is False
    assert _clear(tmp_path) is False
    assert _clear(tmp_path, provider="copilot", started_at=NOW + 1) is False
    assert path.read_text(encoding="utf-8") == before


def test_retry_inside_the_halted_request_clears(tmp_path):
    state.record_provider_halt(tmp_path, "zai", NOW + 100, now=NOW, request_id="r1")
    assert _clear(tmp_path, started_at=NOW - 1, request_id="r1") is True


def test_repeated_halt_moves_the_recording_time(tmp_path):
    state.record_provider_halt(tmp_path, "zai", NOW + 100, now=NOW, request_id="r1")
    state.record_provider_halt(tmp_path, "zai", NOW + 50, now=NOW + 3, request_id="r2")
    assert _clear(tmp_path, started_at=NOW + 1, request_id="r1") is False  # older than the second halt
    assert state.provider_halts(tmp_path, now=NOW) == {"zai": NOW + 100}


def test_entries_from_older_versions(tmp_path):
    path = tmp_path / "provider_halts.json"
    path.write_text('{"zai": %f, "copilot": %f, "x": {"reopens": "soon"}, "y": null}' % (NOW + 100, NOW - 1),
                    encoding="utf-8")
    assert state.provider_halts(tmp_path, now=NOW) == {"zai": NOW + 100}
    assert _clear(tmp_path) is True
    assert state.provider_halts(tmp_path, now=NOW) == {}
