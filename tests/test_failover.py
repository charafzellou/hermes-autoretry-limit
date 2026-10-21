from autoresume_plugin import failover, limits
from autoresume_plugin.failover import Plan, Route

NOW = 1_800_000_000.0
H = 3600.0
norm = limits.normalize_provider


def test_load_routes_primary_then_chain_in_order():
    cfg = {"model": {"provider": "anthropic", "default": "claude-opus-5-5"},
           "fallback_providers": [{"provider": "openai-codex", "model": "gpt-5-codex"},
                                  {"provider": "glm", "model": "glm-4.6"},
                                  {"provider": "copilot", "model": "gpt-5"}]}
    assert failover.load_routes(cfg, norm) == [
        Route("anthropic", "claude-opus-5-5", "anthropic"),
        Route("openai-codex", "gpt-5-codex", "openai-codex"),
        Route("glm", "glm-4.6", "zai"),
        Route("copilot", "gpt-5", "copilot"),
    ]


def test_load_routes_legacy_key_dedupe_and_malformed():
    cfg = {"model": {"provider": "anthropic", "model": "m"},
           "fallback_providers": [{"provider": "zai", "model": "glm-4.6"},
                                  {"provider": "zai", "model": "GLM-4.6"},   # duplicate
                                  {"provider": "", "model": "x"},           # malformed
                                  "nonsense"],
           "fallback_model": {"provider": "copilot", "model": "gpt-5"}}
    assert [r.key for r in failover.load_routes(cfg, norm)] == ["anthropic", "zai", "copilot"]


def test_load_routes_unknown_provider_keeps_lowercased_slug():
    cfg = {"fallback_providers": [{"provider": "Custom", "model": "m"}]}
    assert failover.load_routes(cfg, norm) == [Route("Custom", "m", "custom")]


def test_load_routes_empty():
    assert failover.load_routes({}, norm) == []
    assert failover.load_routes(None, norm) == []
    assert failover.load_routes({"model": "bare-string-model"}, norm) == []


ROUTES = [Route("anthropic", "claude-opus-5-5", "anthropic"), Route("openai-codex", "gpt-5-codex", "openai-codex"),
          Route("zai", "glm-4.6", "zai"), Route("copilot", "gpt-5", "copilot")]


def reopen_from(table):
    """Route key -> reopen epoch; missing key or None = usable now."""
    return lambda route: table.get(route.key)


def plan(halted, halted_epoch, table, routes=ROUTES):
    return failover.plan_after_halt(halted, halted_epoch, routes, reopen_from(table), now=NOW, min_delay=120)


def test_failover_to_first_usable_later_route():
    p = plan("anthropic", NOW + 5 * H, {"openai-codex": NOW + 2 * H})
    assert p.mode == "failover" and p.next_route.key == "zai"


def test_wait_resumes_at_earliest_reopen_of_any_route():
    p = plan("anthropic", NOW + 5 * H, {"openai-codex": NOW + 2 * H, "zai": NOW + H, "copilot": NOW + 9 * H})
    assert p == Plan("wait", NOW + H, None)


def test_only_routes_after_the_halted_one_count_for_failover():
    # Hermes walks forward from the current fallback; it never returns to the primary mid-turn.
    p = plan("zai", NOW + 3 * H, {"openai-codex": NOW + 2 * H, "copilot": NOW + 9 * H})  # anthropic usable
    assert p == Plan("wait", NOW + 120, None)  # primary already open: resume ASAP (min delay)


def test_halted_provider_not_in_routes_considers_all_others():
    p = plan("anthropic", NOW + 5 * H, {"openai-codex": NOW + 2 * H}, routes=ROUTES[1:3])
    assert p.mode == "failover" and p.next_route.key == "zai"


def test_no_routes_waits_for_halted_provider():
    assert plan("anthropic", NOW + 5 * H, {}, routes=[]) == Plan("wait", NOW + 5 * H, None)


def test_wait_clamps_to_min_delay():
    assert plan("anthropic", NOW + 5, {}, routes=ROUTES[:1]) == Plan("wait", NOW + 120, None)


def test_other_models_on_the_halted_provider_are_not_alternatives():
    routes = [Route("anthropic", "claude-opus", "anthropic"), Route("anthropic", "claude-sonnet", "anthropic"),
              Route("openai-codex", "gpt-5", "openai-codex")]
    p = plan("anthropic", NOW + 5 * H, {"openai-codex": NOW + 2 * H}, routes=routes)
    assert p == Plan("wait", NOW + 2 * H, None)


def test_past_reopen_epoch_counts_as_usable():
    p = plan("anthropic", NOW + 5 * H, {"openai-codex": NOW - 1})
    assert p.mode == "failover" and p.next_route.key == "openai-codex"


def test_first_open_route():
    table = {"anthropic": NOW + H, "openai-codex": NOW + H}
    assert failover.first_open_route(ROUTES, reopen_from(table), now=NOW).key == "zai"
    closed = {r.key: NOW + H for r in ROUTES}
    assert failover.first_open_route(ROUTES, reopen_from(closed), now=NOW) is None
