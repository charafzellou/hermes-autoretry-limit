"""Which provider route can carry on after a usage-window halt (pure: no I/O, no
sibling imports; the caller injects provider normalisation and usage lookups).

A *route* is one (provider, model) pair Hermes can run on: the primary ``model:``
of config.yaml first, then ``fallback_providers`` (legacy ``fallback_model``
appended) in the user's order, the same order Hermes's own fallback walk uses
(agent/chat_completion_helpers.py: try_activate_fallback).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional


@dataclass(frozen=True)
class Route:
    provider: str  # slug as written in config.yaml
    model: str
    key: str       # plugin's canonical slug when known, else the lowercased slug


@dataclass(frozen=True)
class Plan:
    mode: str                    # "failover" (Hermes switches in-turn) | "wait" (schedule a resume)
    resume_epoch: float
    next_route: Optional[Route]  # the usable route, failover mode only


def _primary_entry(config: Dict[str, Any]) -> Optional[Dict[str, str]]:
    model = config.get("model")
    if not isinstance(model, dict):
        return None  # a bare model string carries no provider
    provider = str(model.get("provider") or "").strip()
    name = str(model.get("default") or model.get("model") or "").strip()
    return {"provider": provider, "model": name} if provider and name else None


def load_routes(config: Any, normalize: Callable[[Any], Optional[str]]) -> List[Route]:
    config = config if isinstance(config, dict) else {}
    entries: List[Dict[str, str]] = []
    primary = _primary_entry(config)
    if primary:
        entries.append(primary)
    for key in ("fallback_providers", "fallback_model"):
        raw = config.get(key)
        for entry in [raw] if isinstance(raw, dict) else raw if isinstance(raw, list) else []:
            if not isinstance(entry, dict):
                continue
            provider = str(entry.get("provider") or "").strip()
            model = str(entry.get("model") or "").strip()
            if provider and model:
                entries.append({"provider": provider, "model": model})
    routes: List[Route] = []
    seen = set()
    for entry in entries:
        route_key = normalize(entry["provider"]) or entry["provider"].lower()
        identity = (route_key, entry["model"].lower())
        if identity in seen:
            continue
        seen.add(identity)
        routes.append(Route(entry["provider"], entry["model"], route_key))
    return routes


ReopenFn = Callable[[Route], Optional[float]]  # None (or a past epoch) = usable now


def _usable(epoch: Optional[float], now: float) -> bool:
    return epoch is None or epoch <= now


def plan_after_halt(halted_key: str, halted_reopen_epoch: float, routes: List[Route],
                    reopen: ReopenFn, *, now: float, min_delay: float) -> Plan:
    """Failover if a route Hermes will still try THIS turn (those after the halted
    one, other providers only) is usable; otherwise wait for the earliest reopen of
    ANY other route or the halted provider, never sooner than ``min_delay``."""
    keys = [r.key for r in routes]
    start = keys.index(halted_key) + 1 if halted_key in keys else 0
    known: Dict[int, Optional[float]] = {}
    for i in range(start, len(routes)):
        if routes[i].key == halted_key:
            continue
        known[i] = reopen(routes[i])
        if _usable(known[i], now):
            return Plan("failover", max(halted_reopen_epoch, now + min_delay), routes[i])
    earliest = halted_reopen_epoch
    for i, route in enumerate(routes):
        if route.key == halted_key:
            continue
        epoch = known[i] if i in known else reopen(route)
        earliest = min(earliest, now if _usable(epoch, now) else epoch)
    return Plan("wait", max(earliest, now + min_delay), None)


def usable_after(halted_key: str, routes: List[Route], reopen: ReopenFn, *, now: float) -> List[Route]:
    """The routes ``plan_after_halt`` leaves the turn to: usable, after the halted one, on
    other providers."""
    keys = [r.key for r in routes]
    start = keys.index(halted_key) + 1 if halted_key in keys else 0
    return [r for r in routes[start:] if r.key != halted_key and _usable(reopen(r), now)]


def first_open_route(routes: List[Route], reopen: ReopenFn, *, now: float) -> Optional[Route]:
    for route in routes:
        if _usable(reopen(route), now):
            return route
    return None
