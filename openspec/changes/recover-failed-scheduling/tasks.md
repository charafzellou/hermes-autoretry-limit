# Tasks

## 1. Recovery

- [ ] 1.1 Try once more in `schedule_resume_job`, and store an unscheduled marker if there is none; verify with tests, including an older job that stays in charge
- [ ] 1.2 Treat an unscheduled marker as not pending on a new halt, and keep old one-shot jobs from claiming it; verify with tests
- [ ] 1.3 Retry in the background from the hooks and at plugin load, with the 5-minute limit; verify with tests for a passed reset, two processes and a session that continues first

## 2. Missing scheduler

- [ ] 2.1 Detect Hermes's warning, log it and note it in the marker; verify against the real text captured from Hermes
- [ ] 2.2 Show both situations in the status; verify the output

## 3. Documentation and integration

- [ ] 3.1 Update the three documentation pages; verify that no text says a failed first job is only logged
- [ ] 3.2 Extend `tests/e2e_failover.py`: make job creation fail for one halt, then confirm that a later call in another session creates the job
- [ ] 3.3 Run the full test suite, `tests/e2e_failover.py` and `openspec validate --all --strict`; verify all three pass
