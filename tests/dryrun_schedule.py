"""Dry-run: schedule a real hourly `hermes cron` resume job, first due in 6 hours, using
the INSTALLED plugin, so the full write path (script -> hermes cron create) is
exercised. Run with Hermes's interpreter:

    <Hermes's Python> tests/dryrun_schedule.py

Clean up afterwards:
    hermes cron list            # note the job id printed below
    hermes cron remove <job_id>
    rm "$HERMES_HOME"/scripts/autoresume_dryrun_000-*.py
"""
from datetime import datetime, timedelta, timezone

from hermes_env import find_hermes, load_plugin

find_hermes()
from hermes_constants import get_hermes_home  # noqa: E402

plugin = load_plugin(get_hermes_home() / "plugins" / "hermes-autoretry-limit")
job = plugin.schedule_resume_job(session_id="dryrun_000",
                                 resume_at=datetime.now(timezone.utc) + timedelta(hours=6))
print("scheduled job:", job)
