"""End-to-end failover check in a throwaway HERMES_HOME. No real provider, no real
quota, your real ~/.hermes is never touched. Run with Hermes's interpreter:

    <Hermes's Python> tests/e2e_failover.py

A (failover): primary zai -> fake server answering 429/1308; fallback_providers = one
   fake OpenAI-compatible route answering E2E-OK. Expect: reply E2E-OK, zai hit
   before the ok route, no resume job, no session marker.
B (wait): same primary, no fallback. Expect: one resume job in `hermes cron list`,
   a marker with mode=wait; the generated script says "early" (fires too soon), and
   after back-dating the marker it says "hop" (zai still recorded as halted) with
   still only that one job.
C (copilot bench): fallback = [copilot (402 quota_exceeded), ok]. Run 1 tries copilot once
   and benches it until the 1st of next month 00:00 UTC; run 2 never sends copilot a request.
D (second credential): zai has two keys and only the second has usage left. Expect: the
   same turn succeeds on zai, and neither a halt record nor a marker is left behind.
E (maximum wait): max_wait_hours, set with `hermes config set`, stops a long wait from being
   scheduled and makes a waiting job end as "expired".
F (recovery): `hermes cron create` fails for one halt. Expect: a marker without a job. Once the
   cause is gone, Hermes's backend creates the job by itself; if that backend has ended, a call
   in another session does.
G (spacing): two sessions halt at the same limit. Expect: two jobs, at least 5 minutes apart.
H (cleanup): one of those jobs retired 8 days ago. Expect: it is removed with its output and
   script when the other one retires; that one and the user's own cron job stay.
I (broken fallback): the only fallback is not set up, or rejects the login. Expect: a resume for
   the halted provider once the turn has failed, and a job that ignores that fallback.
"""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8765


def wait_port():
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=0.2).close()
            return
        except OSError:
            time.sleep(0.1)
    raise SystemExit("fake server did not start")


def make_home(base: Path, name: str, fallback_yaml: str) -> Path:
    home = base / name
    shutil.copytree(ROOT, home / "plugins" / "hermes-autoretry-limit",
                    ignore=shutil.ignore_patterns(".git", "state", "__pycache__", ".hermes", "tests"))
    (home / "config.yaml").write_text(
        f"model:\n  provider: zai\n  default: glm-4.6\n  base_url: http://127.0.0.1:{PORT}/zai/v4\n"
        f"  context_length: 128000\n{fallback_yaml}"
        "plugins:\n  enabled:\n    - hermes-autoretry-limit\n"
        "  entries:\n    hermes-autoretry-limit:\n      settings:\n        notify: off\n"
        # A new home otherwise downloads its default plugins in the background, and each one
        # reloads all plugins: a hook that fires during a reload is lost, at random.
        "security:\n  allow_lazy_installs: false\n", encoding="utf-8")
    seed_copilot_jwt(home)
    return home


# Hermes only accepts gho_/github_pat_/ghu_ Copilot tokens and exchanges them at
# api.github.com. Pre-seeding the profile's exchanged-token cache (hermes_cli/copilot_auth.py
# _load_jwt_from_disk) keeps the copilot route fully offline: no request ever leaves 127.0.0.1.
COPILOT_TOKEN = "github_pat_e2edummy"


def seed_copilot_jwt(home: Path) -> None:
    fp = hashlib.sha256(COPILOT_TOKEN.encode()).hexdigest()[:16]  # copilot_auth._token_fingerprint
    (home / ".copilot_jwt.json").write_text(json.dumps({fp: {
        "api_token": "e2e-dummy-copilot-api-token", "expires_at": time.time() + 3600,
        "base_url": f"http://127.0.0.1:{PORT}/copilot/v1"}}), encoding="utf-8")


OK_ROUTE = (f"  - provider: custom\n    model: fake-ok\n"
            f"    base_url: http://127.0.0.1:{PORT}/ok/v1\n    key_env: FAKE_OK_KEY\n")
COPILOT_ROUTE = f"  - provider: copilot\n    model: gpt-5\n    base_url: http://127.0.0.1:{PORT}/copilot/v1\n"


def hermes(home: Path, *args: str, timeout: int = 300) -> subprocess.CompletedProcess:
    env = dict(os.environ, HERMES_HOME=str(home), GLM_API_KEY="e2e-dummy", FAKE_OK_KEY="e2e-dummy",
               COPILOT_GITHUB_TOKEN=COPILOT_TOKEN,
               GLM_BASE_URL=f"http://127.0.0.1:{PORT}/zai/v4")
    return subprocess.run(["hermes", *args], env=env, capture_output=True, text=True, timeout=timeout)


def markers(home: Path):
    state = home / "plugins" / "hermes-autoretry-limit" / "state"
    return [p for p in state.glob("*.json") if p.name != "provider_halts.json"] if state.exists() else []


def main() -> int:
    tmp = os.environ.get("TMPDIR")  # git-bash exports an MSYS path like /tmp that native Python cannot use
    base = Path(tempfile.mkdtemp(prefix="autoretry-e2e-", dir=tmp if tmp and os.path.isdir(tmp) else None))
    log = base / "requests.log"
    server = subprocess.Popen([sys.executable, str(ROOT / "tests" / "fake_provider_server.py"), str(PORT), str(log)])
    try:
        wait_port()

        # --- A: failover -------------------------------------------------------------
        home = make_home(base, "a", "fallback_providers:\n" + OK_ROUTE)
        out = hermes(home, "chat", "-q", "Reply with exactly E2E-OK", "--oneshot", "-Q")
        print("A stdout:", out.stdout[-300:].strip(), "| rc", out.returncode)
        posts = [line for line in log.read_text(encoding="utf-8").splitlines() if line.startswith("POST")]
        print("A requests:", posts)
        assert "E2E-OK" in out.stdout, out.stderr[-2000:]
        assert posts and posts[0].startswith("POST /zai/"), posts
        assert any(p.startswith("POST /ok/") for p in posts), posts
        assert markers(home) == [], "failover mode must not leave a pending resume"
        assert "hermes-autoretry-limit-" not in hermes(home, "cron", "list").stdout
        print("A OK: switched provider in-turn, nothing scheduled")

        # --- B: everything exhausted -> wait ----------------------------------------
        home = make_home(base, "b", "")
        out = hermes(home, "chat", "-q", "Reply with exactly E2E-OK", "--oneshot", "-Q")
        print("B rc", out.returncode, "| tail:", (out.stdout + out.stderr)[-300:].strip())
        found = markers(home)
        assert len(found) == 1, found
        marker = json.loads(found[0].read_text(encoding="utf-8"))
        assert marker["mode"] == "wait" and marker["provider"] == "zai", marker
        assert "hermes-autoretry-limit-" in hermes(home, "cron", "list").stdout
        script, = (home / "scripts").glob(f"autoresume_{found[0].stem}-*.py")
        run = lambda: subprocess.run([sys.executable, str(script)], env=dict(os.environ, HERMES_HOME=str(home)),
                                     capture_output=True, text=True, timeout=120).stdout  # current home and script
        assert run().strip().endswith(": early"), "fired 30 min early must be gated"
        marker["fire_at"] = marker["reset_at"] = "2000-01-01T00:00:00+00:00"
        found[0].write_text(json.dumps(marker), encoding="utf-8")
        assert run().strip().endswith(": hop"), "zai still recorded halted -> re-check later"
        assert hermes(home, "cron", "list").stdout.count(marker["job_name"]) == 1, "a hop must not add jobs"
        sid = marker["session_id"]
        files = {p.name: p.read_bytes() for p in found[0].parent.iterdir()}
        status = hermes(home, "autoretry", "status")
        assert status.returncode == 0 and all(
            text in status.stdout for text in (sid, "checking every hour", "0 of 3", "zai            until")), status
        assert files == {p.name: p.read_bytes() for p in found[0].parent.iterdir()}, "status must not write"
        print("B status:\n" + status.stdout)
        assert hermes(home, "autoretry", "cancel", "no-such-session").returncode != 0
        cancelled = hermes(home, "autoretry", "cancel", sid[:20])
        assert cancelled.returncode == 0 and sid in cancelled.stdout, cancelled.stdout + cancelled.stderr
        assert not markers(home) and run().strip().endswith(": obsolete"), "cancelled resume must not run"
        # Hermes itself did not start this run, so the job shows as limited to one more run.
        job, = json.loads((home / "cron" / "jobs.json").read_text(encoding="utf-8"))["jobs"]
        assert job["name"] == marker["job_name"] and job["repeat"]["times"] == 1, "its job must retire"
        print("B OK: one hourly job; script gates 'early', hops while closed, stops once cancelled")

        # --- C: Copilot monthly bench ------------------------------------------------
        home = make_home(base, "c", "fallback_providers:\n" + COPILOT_ROUTE + OK_ROUTE)
        # Hermes ships Copilot as a plugin of its own. This download is the test's only network use.
        added = hermes(home, "plugins", "install", "github-copilot", "--enable")
        assert added.returncode == 0, "installing Hermes's github-copilot plugin failed:\n" + added.stderr[-2000:]
        start = len(log.read_text(encoding="utf-8").splitlines())
        out = hermes(home, "chat", "-q", "Reply with exactly E2E-OK", "--oneshot", "-Q")
        posts = [l for l in log.read_text(encoding="utf-8").splitlines()[start:] if l.startswith("POST")]
        print("C run 1 requests:", posts)
        assert any(p.startswith("POST /copilot/") for p in posts), "Hermes did not try the copilot route"
        assert "E2E-OK" in out.stdout, out.stderr[-2000:]
        halts = json.loads((home / "plugins" / "hermes-autoretry-limit" / "state" /
                            "provider_halts.json").read_text(encoding="utf-8"))
        month = datetime.fromtimestamp(halts["copilot"]["reopens"], tz=timezone.utc)
        assert (month.day, month.hour, month.minute) == (1, 0, 0) and halts["copilot"]["reopens"] > time.time(), halts
        start = len(log.read_text(encoding="utf-8").splitlines())
        out = hermes(home, "chat", "-q", "Reply with exactly E2E-OK", "--oneshot", "-Q")
        posts = [l for l in log.read_text(encoding="utf-8").splitlines()[start:] if l.startswith("POST")]
        print("C run 2 requests:", posts)
        assert "E2E-OK" in out.stdout, out.stderr[-2000:]
        assert not any(p.startswith("POST /copilot/") for p in posts), "benched copilot was tried again"
        # Hermes's own credential pool also benches the 402'd token (1 h), so prove the skip came
        # from the plugin's wrapper (it runs before Hermes's own checks) via its log line.
        agent_log = (home / "logs" / "agent.log").read_text(encoding="utf-8", errors="replace")
        assert "fallback skip copilot, monthly allowance spent" in agent_log, "plugin wrapper did not skip"
        print("C OK: copilot tried once, benched until", month.isoformat(), "and skipped afterwards")
        # --- D: recovery on another credential of the halted provider -------------------
        home = make_home(base, "d", "")
        added = hermes(home, "auth", "add", "zai", "--type", "api-key", "--api-key", "e2e-second-account")
        assert added.returncode == 0, added.stderr[-2000:]
        # Hermes only rotates between keys of the same endpoint; `auth add` stored the real one.
        auth = json.loads((home / "auth.json").read_text(encoding="utf-8"))
        for entry in auth["credential_pool"]["zai"]:
            entry["base_url"] = f"http://127.0.0.1:{PORT}/zai/v4"
        (home / "auth.json").write_text(json.dumps(auth), encoding="utf-8")
        start = len(log.read_text(encoding="utf-8").splitlines())
        out = hermes(home, "chat", "-q", "Reply with exactly E2E-OK", "--oneshot", "-Q")
        posts = [l for l in log.read_text(encoding="utf-8").splitlines()[start:] if l.startswith("POST")]
        print("D requests:", posts)
        assert "E2E-OK" in out.stdout and len(posts) >= 2, out.stderr[-2000:]
        halts = json.loads((home / "plugins" / "hermes-autoretry-limit" / "state" /
                            "provider_halts.json").read_text(encoding="utf-8"))
        assert halts == {} and not markers(home), f"stale state after recovery: {halts}"
        print("D OK: second credential answered, halt record cleared")
        # --- E: maximum wait, set the way a user does ------------------------------------
        home = make_home(base, "e", "")
        setting = "plugins.entries.hermes-autoretry-limit.settings.max_wait_hours"
        assert hermes(home, "config", "set", setting, "0.1").returncode == 0
        hermes(home, "chat", "-q", "Reply with exactly E2E-OK", "--oneshot", "-Q")  # reopens in 30 min
        assert not markers(home), "a wait beyond the maximum must not be scheduled"
        assert "beyond the maximum wait" in (home / "logs" / "agent.log").read_text(encoding="utf-8", errors="replace")
        assert hermes(home, "config", "set", setting, "2").returncode == 0
        hermes(home, "chat", "-q", "Reply with exactly E2E-OK", "--oneshot", "-Q")
        found, = markers(home)
        marker = json.loads(found.read_text(encoding="utf-8"))
        marker["scheduled_at"] = datetime.fromtimestamp(time.time() - 5 * 3600, tz=timezone.utc).isoformat()
        found.write_text(json.dumps(marker), encoding="utf-8")
        script, = (home / "scripts").glob(f"autoresume_{found.stem}-*.py")
        assert run().strip().endswith(": expired"), "the job must read the setting too"
        assert not markers(home)
        print("E OK: max_wait_hours applies to a new halt and to a waiting job")
        # --- F: the job cannot be created at first ------------------------------------------
        for backend_survives in (True, False):
            home = make_home(base, f"f{backend_survives:d}", "")
            blocked = home / "cron" / "jobs.json"
            blocked.mkdir(parents=True)  # a folder in place of the job store: `hermes cron create` fails
            hermes(home, "chat", "-q", "Reply with exactly E2E-OK", "--oneshot", "-Q")
            found, = markers(home)
            marker = json.loads(found.read_text(encoding="utf-8"))
            assert marker.get("unscheduled") and "job_name" not in marker, marker
            assert "not scheduled yet" in hermes(home, "autoretry", "status").stdout
            if not backend_survives:
                hermes(home, "gateway", "stop", "--yes")
            blocked.rmdir()
            marker["tried_at"] -= 600
            found.write_text(json.dumps(marker), encoding="utf-8")
            if not backend_survives:
                hermes(home, "chat", "-q", "Reply with exactly E2E-OK", "--oneshot", "-Q")  # another session
            deadline = time.time() + 90  # the backend looks once a minute
            while "job_name" not in marker and time.time() < deadline:
                time.sleep(0.5)
                marker = json.loads(found.read_text(encoding="utf-8"))
            assert marker.get("job_name") and "unscheduled" not in marker, marker
            jobs = json.loads(blocked.read_text(encoding="utf-8"))["jobs"]
            assert marker["job_name"] in [job["name"] for job in jobs]
            assert len(list((home / "scripts").glob("autoresume_*.py"))) == len(jobs), "failed tries left scripts"
            print("F OK: job creation failed, then worked", "in the background" if backend_survives
                  else "after a call in another session")
        # --- G: two sessions stopped by one limit --------------------------------------------
        home = make_home(base, "g", "")
        for _ in range(2):
            hermes(home, "chat", "-q", "Reply with exactly E2E-OK", "--oneshot", "-Q")
        waiting = [json.loads(p.read_text(encoding="utf-8")) for p in markers(home)]
        jobs = {job["name"]: job for job in json.loads((home / "cron" / "jobs.json").read_text(encoding="utf-8"))["jobs"]}
        assert len(waiting) == len(jobs) == 2, (waiting, jobs)
        minutes = [int(jobs[m["job_name"]]["schedule"]["expr"].split()[0]) for m in waiting]
        apart = min((minutes[0] - minutes[1]) % 60, (minutes[1] - minutes[0]) % 60)
        assert apart >= 5, minutes
        print("G OK: two waiting sessions check at different minutes:", *sorted(minutes))

        # --- H: jobs that retired long ago are removed ---------------------------------------
        (home / "scripts" / "own.py").write_text("print('mine')", encoding="utf-8")
        assert hermes(home, "cron", "create", "0 0 * * *", "--name", "my-own-job", "--script", "own.py",
                      "--no-agent", "--deliver", "local").returncode == 0
        assert hermes(home, "autoretry", "cancel", "--all").returncode == 0
        old, new = (m["job_name"] for m in waiting)
        old_script, new_script = (home / "scripts" / f"autoresume_{name.removeprefix('hermes-autoretry-limit-')}.py"
                                  for name in (old, new))
        output = home / "cron" / "output" / jobs[old]["id"]
        output.mkdir(parents=True, exist_ok=True)
        (output / "run.md").write_text("saved output", encoding="utf-8")
        script = old_script
        assert run().strip().endswith(": obsolete") and old_script.exists()
        record = home / "plugins" / "hermes-autoretry-limit" / "state" / ".retired"
        retired = json.loads(record.read_text(encoding="utf-8"))
        assert list(retired) == [old], retired
        record.write_text(json.dumps({old: retired[old] - 8 * 24 * 3600}), encoding="utf-8")
        script = new_script
        assert run().strip().endswith(": obsolete")
        left = {job["name"] for job in json.loads((home / "cron" / "jobs.json").read_text(encoding="utf-8"))["jobs"]}
        assert left == {new, "my-own-job"}, left
        assert not output.exists() and not old_script.exists() and new_script.exists()
        assert (home / "scripts" / "own.py").exists() and list(json.loads(record.read_text(encoding="utf-8"))) == [new]
        print("H OK: a job retired 8 days ago is removed with output and script, everything else stays")
        # --- I: fallbacks that do not work ----------------------------------------------------
        rejected = OK_ROUTE.replace("/ok/v1", "/bad/v1").replace("fake-ok", "fake-bad")
        for name, chain, key in (("not set up", COPILOT_ROUTE, "copilot/gpt-5"), ("login rejected", rejected, "custom/fake-bad")):
            home = make_home(base, "i" + key[:2], "fallback_providers:\n" + chain)  # no copilot plugin in this home
            hermes(home, "chat", "-q", "Reply with exactly E2E-OK", "--oneshot", "-Q")
            found, = markers(home)
            marker = json.loads(found.read_text(encoding="utf-8"))
            assert marker["provider"] == "zai" and marker["skip_routes"] == [key.split("/")], marker
            assert key in hermes(home, "autoretry", "status").stdout
            marker["fire_at"] = "2000-01-01T00:00:00+00:00"
            found.write_text(json.dumps(marker), encoding="utf-8")
            script, = (home / "scripts").glob("autoresume_*.py")
            assert run().strip().endswith(": hop"), "the broken fallback must not count as open"
            print(f"I OK: fallback {name}, resume scheduled for the halted provider")
        print("E2E OK")
        return 0
    finally:
        for config in base.glob("*/config.yaml"):  # each home's chats left a backend running
            hermes(config.parent, "gateway", "stop", "--yes")
        server.terminate()
        server.wait(timeout=10)
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
