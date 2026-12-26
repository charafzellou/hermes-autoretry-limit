"""hermes-autoretry-limit: detection, failover planning and scheduled resume.

Per failed provider attempt Hermes fires, in this order and in the same process
(agent/turn_api_error.py):

1. ``transform_api_error_classification`` (Transform). For a subscription
   usage-window halt (Anthropic Claude Pro/Max, OpenAI Codex, Z.AI GLM Coding Plan,
   GitHub Copilot; see limits.classify_halt) return a fail-fast ``billing`` verdict
   with ``should_fallback=True``. Hermes stops retrying the closed window and walks
   its own ``fallback_providers`` chain (config.yaml) to the next route, in-turn.
2. ``api_request_error`` (Observer). Records the halt, then failover.plan_after_halt
   decides. If a route Hermes will still try this turn is usable, nothing is
   scheduled. Otherwise ONE hourly ``hermes cron`` job is created, timed to the
   earliest moment any configured route reopens.

``post_api_request`` deletes a session's pending-resume marker as soon as a call
succeeds again, so a queued job retires without resuming. Calls made by the job's own
resume attempt don't count: ``pre_llm_call`` recognises that turn by its message, so a
resume that dies halfway can be retried. The generated cron script calls
:func:`run_scheduled_resume`. Returning to the primary once it reopens is Hermes's
own restore_primary_runtime.
"""

from __future__ import annotations

import functools
import logging
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from . import failover, limits, state
    from .schedule import retire_job, schedule_resume_job
except ImportError:
    # This file lives at the repo root, which is also the pytest rootdir: pytest
    # creates a Package node for any directory with an __init__.py and imports
    # the file as a bare top-level module named "__init__", where relative
    # imports have no parent package. Hermes itself always loads the plugin as a
    # real package (hermes_plugins.<slug> with __path__ set), so only tests hit
    # this branch. Sibling modules are deliberately self-contained (no relative
    # imports), so loading them standalone is safe.
    import importlib.util
    import sys

    def _load_standalone(stem: str):
        name = f"_autoresume_standalone_{stem}"
        if name not in sys.modules:
            spec = importlib.util.spec_from_file_location(
                name, Path(__file__).resolve().parent / f"{stem}.py")
            assert spec is not None and spec.loader is not None
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            spec.loader.exec_module(mod)
        return sys.modules[name]

    limits = _load_standalone("limits")
    failover = _load_standalone("failover")
    state = _load_standalone("state")
    _schedule = _load_standalone("schedule")
    retire_job = _schedule.retire_job
    schedule_resume_job = _schedule.schedule_resume_job

logger = logging.getLogger("plugin.claude_usage_autoresume")

_STATE_DIR = Path(__file__).resolve().parent / "state"

# The reason our transform hands Hermes; the observer only acts on it.
_FAIL_FAST_REASON = "billing"  # outside Hermes's RETRYABLE_CLIENT_REASONS -> no retry loop

# canonical provider -> (stashed_at, Halt). Written by the transform hook and
# consumed milliseconds later by api_request_error for the same attempt.
_PENDING: Dict[str, Tuple[float, limits.Halt]] = {}
_PENDING_TTL_SECONDS = 60
# How long a fired job waits for its marker before deciding the session has moved on.
_MARKER_GRACE_SECONDS = 10
# Resume attempts per halt, so a session that keeps failing cannot use up quota forever.
_MAX_RESUME_ATTEMPTS = 3
# An attempt that never reported its end may still be running this long after its start
# (e.g. the gateway restarted meanwhile). Just under the hourly interval.
_ATTEMPT_BUSY_SECONDS = 55 * 60
# A job running this long before its marker's fire_at is an hourly run ahead of the reset.
_EARLY_SLACK_SECONDS = 120


def _iso_epoch(value: Any) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except Exception:
        return None


def _resume_still_pending(marker: Optional[Dict[str, Any]], now: float) -> bool:
    """True while a previously scheduled resume for this session is not due yet."""
    fire_at = _iso_epoch((marker or {}).get("fire_at"))
    return fire_at is not None and fire_at > now


def _load_hermes_config() -> Dict[str, Any]:
    """config.yaml as Hermes sees it ({} outside Hermes: tests, bare interpreter)."""
    try:
        from hermes_cli.config import load_config
        return load_config() or {}
    except Exception:
        return {}


def _routes() -> List["failover.Route"]:
    return failover.load_routes(_load_hermes_config(), limits.normalize_provider)


def _route_reopen_epoch(route: "failover.Route", *, now: float) -> Optional[float]:
    """When ``route`` is usable again; None = usable now. Unknown usage (no usage API,
    lookup failed) counts as usable: trying it costs at most one fast-failing call."""
    known = []
    recorded = state.provider_halts(_STATE_DIR, now=now).get(route.key)
    if recorded:
        known.append(recorded)
    if limits.normalize_provider(route.key) is not None:
        epoch = limits.blocking_reset_epoch(limits.fetch_windows_cached(route.key),
                                            now=now, model=route.model)
        if epoch:
            known.append(epoch)
    return max(known) if known else None


# Monthly-plan bench (GitHub Copilot). Hermes's own fallback walk must not even send
# a request to a provider whose monthly allowance is spent, so we wrap Hermes's
# private skip check. Installed lazily from the hooks (agent modules are loaded by
# then; importing them at plugin discovery risks import cycles). Fail-open: if
# Hermes renames the function, Copilot just gets one instant 402 per walk again.
_FALLBACK_SKIP_INSTALLED = False
_FALLBACK_SKIP_WARNED = False


def _monthly_bench_until(provider: Any, *, now: Optional[float] = None) -> Optional[float]:
    """Reset epoch while a monthly-plan provider's allowance is spent, else None."""
    key = limits.normalize_provider(provider)
    if key not in limits.MONTHLY_PROVIDERS:
        return None
    return state.provider_halts(_STATE_DIR, now=now).get(key)


def _ensure_fallback_skip() -> bool:
    """Wrap agent.chat_completion_helpers._should_skip_fallback_candidate once.
    True = wrapper active in this process."""
    global _FALLBACK_SKIP_INSTALLED, _FALLBACK_SKIP_WARNED
    if _FALLBACK_SKIP_INSTALLED:
        return True
    try:
        from agent import chat_completion_helpers as cch
    except Exception:
        return False  # not inside Hermes (unit tests, the cron script's own process)
    original = getattr(cch, "_should_skip_fallback_candidate", None)
    if not callable(original):
        if not _FALLBACK_SKIP_WARNED:
            _FALLBACK_SKIP_WARNED = True
            logger.warning("hermes-autoretry-limit: Hermes no longer has agent.chat_completion_helpers."
                           "_should_skip_fallback_candidate; a spent Copilot allowance will be tried "
                           "again (one instant 402) on each fallback walk")
        return False
    if not getattr(original, "_autoretry_monthly_skip", False):
        @functools.wraps(original)
        def skip_spent_monthly_provider(*args: Any, **kwargs: Any) -> Any:
            try:
                fb = kwargs.get("fb", args[1] if len(args) > 1 else None)
                provider = kwargs.get("fb_provider", args[3] if len(args) > 3 else None) or (
                    fb.get("provider") if isinstance(fb, dict) else None)
                until = _monthly_bench_until(provider)
                if until:
                    logger.info("hermes-autoretry-limit: fallback skip %s, monthly allowance spent "
                                "until %s", provider,
                                datetime.fromtimestamp(until, tz=timezone.utc).isoformat(timespec="minutes"))
                    return True
            except Exception:
                logger.debug("hermes-autoretry-limit: monthly skip check failed (fail-open)", exc_info=True)
            return original(*args, **kwargs)

        skip_spent_monthly_provider._autoretry_monthly_skip = True  # type: ignore[attr-defined]
        cch._should_skip_fallback_candidate = skip_spent_monthly_provider
    _FALLBACK_SKIP_INSTALLED = True
    return True


def on_transform_api_error_classification(
    *, provider: Any = None, model: Any = None, status_code: Any = None,
    error_message: Any = None, **_kwargs: Any,
) -> Optional[Dict[str, Any]]:
    """Return a fail-fast verdict for a usage-window halt, else None (Hermes
    classifies normally). Never raises."""
    try:
        _ensure_fallback_skip()  # before Hermes's fallback walk that may follow this error
        halt = limits.classify_halt(provider=provider, model=model, status_code=status_code,
                                    message=str(error_message or ""))
        if halt is None:
            return None
        _PENDING[halt.provider] = (time.time(), halt)
        when = datetime.fromtimestamp(halt.resume_epoch).astimezone().strftime("%Y-%m-%d %H:%M")
        return {
            "reason": _FAIL_FAST_REASON,
            "retryable": False,
            "should_rotate_credential": True,
            "should_fallback": True,
            "message": (f"{halt.provider} subscription usage limit reached (reopens ~{when}). "
                        "hermes-autoretry-limit: switching to the next fallback provider if one "
                        "has usage left, otherwise resuming this session automatically."),
        }
    except Exception:
        logger.exception("hermes-autoretry-limit: transform hook failed (fail-open)")
        return None


def on_api_request_error(
    *, provider: Any = None, session_id: Any = None, reason: Any = None,
    platform: Any = None, api_request_id: Any = None, **_kwargs: Any,
) -> None:
    """Observer: record the halt; schedule a resume only if no route can carry on."""
    try:
        if str(reason or "").strip().lower() != _FAIL_FAST_REASON:
            return
        canonical = limits.normalize_provider(provider)
        stashed = _PENDING.pop(canonical, None) if canonical else None
        if not stashed or time.time() - stashed[0] > _PENDING_TTL_SECONDS:
            return
        halt = stashed[1]
        now = time.time()
        state.record_provider_halt(_STATE_DIR, halt.provider, halt.resume_epoch, now=now,
                                   request_id=str(api_request_id or "") or None)
        sid = str(session_id or "").strip()
        if not sid:
            logger.warning("hermes-autoretry-limit: no session_id on failure payload, cannot schedule resume")
            return
        plan = failover.plan_after_halt(
            halt.provider, halt.resume_epoch, _routes(),
            lambda route: _route_reopen_epoch(route, now=now),
            now=now, min_delay=limits.MIN_RESUME_DELAY_SECONDS)
        if plan.mode == "failover":
            logger.info("hermes-autoretry-limit: %s halted; %s/%s has usage left, Hermes's fallback "
                        "chain switches to it (no resume scheduled)",
                        halt.provider, plan.next_route.provider, plan.next_route.model)
            return
        if _resume_still_pending(state.read_marker(_STATE_DIR, sid), now):
            logger.debug("hermes-autoretry-limit: resume already pending for session %s", sid)
            return
        resume_at = datetime.fromtimestamp(plan.resume_epoch, tz=timezone.utc)
        job = schedule_resume_job(session_id=sid, resume_at=resume_at)
        if not job:
            return  # already logged; marker untouched, so the next halt retries scheduling
        state.write_marker(_STATE_DIR, sid, {
            "session_id": sid, "provider": halt.provider, "source": halt.source, "mode": plan.mode,
            "reset_at": resume_at.isoformat(),
            "fire_at": job.fire_at.isoformat(), "job_id": job.job_id, "job_name": job.name,
            "scheduled_at": datetime.now(timezone.utc).isoformat(),
            "platform": platform,
        })
        logger.info("hermes-autoretry-limit: every provider route exhausted (%s halted, %s); resume of "
                    "session %s scheduled at %s (job %s)",
                    halt.provider, halt.source, sid, job.fire_at.isoformat(), job.job_id)
    except Exception:
        logger.exception("hermes-autoretry-limit: on_api_request_error failed (fail-open)")


def on_pre_llm_call(*, session_id: Any = None, turn_id: Any = None, user_message: Any = None,
                    **_kwargs: Any) -> None:
    """Observer: when a turn starts with the message of a running resume attempt, note its
    turn id. The message is the only thing that reaches the plugin: turns run in Hermes's
    long-lived backend, which does not see the resuming process's environment."""
    try:
        sid = str(session_id or "").strip()
        marker = state.read_marker(_STATE_DIR, sid) if sid and turn_id else None
        prompt = (marker or {}).get("attempt_prompt")
        if prompt and prompt in str(user_message or ""):
            state.update_marker(_STATE_DIR, sid, marker.get("job_name"), {"attempt_turn": str(turn_id)})
    except Exception:
        logger.exception("hermes-autoretry-limit: recognising a resume attempt failed (fail-open)")


def _is_own_attempt(session_id: str, turn_id: Any) -> bool:
    marker = state.read_marker(_STATE_DIR, session_id) if turn_id else None
    return bool(marker) and marker.get("attempt_turn") == str(turn_id)


def on_post_api_request(*, session_id: Any = None, provider: Any = None, started_at: Any = None,
                        api_request_id: Any = None, turn_id: Any = None, **_kwargs: Any) -> None:
    """Observer: a successful call means the session is progressing again; drop its
    pending-resume marker so the queued job finds nothing to do and retires, unless the
    call belongs to that job's own resume attempt, which may still fail. It also means
    the provider is open, whatever its halt record predicted."""
    try:
        _ensure_fallback_skip()  # covers walks after a successful-but-empty/truncated response
        sid = str(session_id or "").strip()
        if sid and not _is_own_attempt(sid, turn_id) and state.delete_marker(_STATE_DIR, sid):
            logger.info("hermes-autoretry-limit: session %s progressing again (via %s); "
                        "queued resume cancelled", sid, provider)
    except Exception:
        logger.exception("hermes-autoretry-limit: cancelling a queued resume failed (fail-open)")
    try:
        key = limits.normalize_provider(provider)
        if key and state.clear_provider_halt(_STATE_DIR, key, started_at=started_at,
                                             request_id=str(api_request_id or "") or None):
            logger.info("hermes-autoretry-limit: %s answered; its halt record is cleared", key)
    except Exception:
        logger.exception("hermes-autoretry-limit: clearing a halt record failed (fail-open)")


def _resume_prompt(marker: Dict[str, Any], now: float, *, attempt: int = 1) -> str:
    """The message that continues a halted session: the facts the model cannot know, then
    how to pick up safely. The marker is written right at the halt, so its
    ``scheduled_at`` is the interruption time; it is left out if unreadable. Hermes closes
    a halted turn with a "send it again" notice, hence "still stands"."""
    def local(epoch: float) -> str:
        return datetime.fromtimestamp(epoch).astimezone().strftime("%Y-%m-%d %H:%M %z")

    halted = _iso_epoch(marker.get("scheduled_at"))
    interrupted = f" at {local(halted)}" if halted is not None else ""
    retry = "The previous automatic attempt to resume it was cut off. " if attempt > 1 else ""
    return (f"This session was interrupted by a usage limit{interrupted} and resumed automatically "
            f"at {local(now)}. {retry}My last request still stands, even if a notice above says it was not "
            "processed or asks me to send it again. Your last step may be incomplete. Check the "
            "current state of files and running processes before continuing, and don't repeat "
            "finished work. If the task was already complete, say so and stop.")


def _launch_resume(session_id: str, prompt: str) -> int:
    proc = subprocess.run(["hermes", "chat", "-q", prompt, "--oneshot",
                           "--resume", session_id, "-Q"], capture_output=True, text=True)
    print(proc.stdout, end="")
    if proc.returncode != 0:
        print(proc.stderr, end="")
        print(f"\n[hermes-autoretry-limit] resume of session {session_id} exited {proc.returncode}")
    return proc.returncode


def _owned_marker(session_id: str, job_name: Optional[str]) -> Optional[Dict[str, Any]]:
    """The session's marker if ``job_name`` owns it. Looks twice: a job can fire in the
    moment between its creation and its marker being written, and must not retire then."""
    marker = state.read_marker(_STATE_DIR, session_id)
    if job_name and (marker or {}).get("job_name") != job_name:
        time.sleep(_MARKER_GRACE_SECONDS)
        marker = state.read_marker(_STATE_DIR, session_id)
    return marker if marker and marker.get("job_name") == job_name else None


def _retire(job_name: Optional[str]) -> None:
    """Stop the hourly job after this run. If that fails, its next run is ``obsolete``
    and tries again. Older one-shot jobs (no name) end on their own: nothing to do."""
    if job_name and not retire_job(job_name):
        print(f"[hermes-autoretry-limit] could not retire job {job_name}; it will try again in an hour")


def _print_manual(session_id: str, note: str) -> None:
    print(f"[hermes-autoretry-limit] {note}; resume manually with: hermes --resume {session_id}")


def _attempt_resume(session_id: str, job_name: str, marker: Dict[str, Any], now: float) -> str:
    """One counted resume attempt. The marker says it is running before the launch, because
    Hermes may kill this whole run at its script timeout; the next hourly run then sees an
    attempt that never ended. The job retires only when nothing is left to retry."""
    attempt = int(marker.get("attempts") or 0) + 1
    prompt = _resume_prompt(marker, now, attempt=attempt)
    if not state.update_marker(_STATE_DIR, session_id, job_name, {
            "attempts": attempt, "attempt_prompt": prompt, "attempt_turn": None,
            "attempt_started_at": datetime.fromtimestamp(now, tz=timezone.utc).isoformat()}):
        _retire(job_name)
        return "obsolete"  # the session moved on while this run was checking
    code = _launch_resume(session_id, prompt)

    marker = state.read_marker(_STATE_DIR, session_id)
    if not marker or marker.get("job_name") != job_name:
        # The user continued the session, or it halted again and a newer job took over.
        _retire(job_name)
        return "resumed" if code == 0 else "obsolete"
    if code == 0 or attempt >= _MAX_RESUME_ATTEMPTS:
        if code != 0:
            _print_manual(session_id, f"attempt {attempt} of {_MAX_RESUME_ATTEMPTS} failed, giving up")
        state.delete_marker(_STATE_DIR, session_id, job_name=job_name)
        _retire(job_name)
        return "resumed" if code == 0 else "resume_failed"
    if not state.update_marker(_STATE_DIR, session_id, job_name, {
            "attempt_started_at": None, "attempt_prompt": None, "attempt_turn": None}):
        _retire(job_name)
        return "obsolete"
    _print_manual(session_id, f"attempt {attempt} of {_MAX_RESUME_ATTEMPTS} failed, trying again in "
                              "about an hour if a provider is usable")
    return "resume_failed"


def _adopt_one_shot(session_id: str, now: float) -> str:
    """An older version's one-shot job found everything closed: hand over to an hourly job."""
    next_check = datetime.fromtimestamp(now, tz=timezone.utc) + timedelta(hours=1)
    job = schedule_resume_job(session_id=session_id, resume_at=next_check)
    if not job:
        print(f"[hermes-autoretry-limit] next-check scheduling FAILED; resume manually with: "
              f"hermes --resume {session_id}")
        return "hop_failed"
    updated = state.update_marker(_STATE_DIR, session_id, None, {
        "reset_at": next_check.isoformat(), "fire_at": job.fire_at.isoformat(),
        "job_id": job.job_id, "job_name": job.name})
    return "hop" if updated else "obsolete"  # the new job then finds no marker and retires


def run_scheduled_resume(session_id: str, *, job_name: Optional[str] = None,
                         now: Optional[float] = None) -> str:
    """Entry point of the generated cron script (schedule.py, which also guards it so an
    unexpected error never fails the cron run). Runs every hour until the job retires.
    Returns the outcome label."""
    now = time.time() if now is None else now
    marker = _owned_marker(session_id, job_name)
    if not marker or marker.get("resumed_at"):
        _retire(job_name)
        return "obsolete"  # session progressed, was already resumed, or has a newer job
    started = _iso_epoch(marker.get("attempt_started_at"))
    if started is not None and now - started < _ATTEMPT_BUSY_SECONDS:
        return "busy"  # an earlier attempt may still be running
    if int(marker.get("attempts") or 0) >= _MAX_RESUME_ATTEMPTS:  # the last one was killed
        _print_manual(session_id, f"all {_MAX_RESUME_ATTEMPTS} resume attempts were cut off or failed")
        state.delete_marker(_STATE_DIR, session_id, job_name=job_name)
        _retire(job_name)
        return "gave_up"
    fire_at = _iso_epoch(marker.get("fire_at") or marker.get("reset_at"))
    if fire_at is not None and now < fire_at - _EARLY_SLACK_SECONDS:
        return "early"  # an hourly run before the reset
    provider = str(marker.get("provider") or "")
    routes = _routes() or [failover.Route(provider, "", provider)]
    if failover.first_open_route(routes, lambda r: _route_reopen_epoch(r, now=now), now=now) is None:
        return "hop" if job_name else _adopt_one_shot(session_id, now)
    if job_name:
        return _attempt_resume(session_id, job_name, marker, now)
    # An older version's one-shot job: one try, nothing left to retry with.
    if not state.update_marker(_STATE_DIR, session_id, None, {
            "resumed_at": datetime.fromtimestamp(now, tz=timezone.utc).isoformat()}):
        return "obsolete"
    if _launch_resume(session_id, _resume_prompt(marker, now)) == 0:
        return "resumed"
    _print_manual(session_id, "resume failed")
    return "resume_failed"


def register(ctx) -> None:
    ctx.register_hook("transform_api_error_classification", on_transform_api_error_classification)
    ctx.register_hook("api_request_error", on_api_request_error)
    ctx.register_hook("pre_llm_call", on_pre_llm_call)
    ctx.register_hook("post_api_request", on_post_api_request)
