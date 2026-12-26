# Tasks

- [x] 1.1 Record each successful retirement in `state/.retired`; verify that a failed retirement is not recorded
- [x] 1.2 Add the cleanup with its age, owner and 10-job limits; verify with tests for every scenario, including a job in use and a job already removed
- [x] 1.3 Run it after a job has retired and its session's work has ended; verify that a failing cleanup leaves the outcome unchanged
- [x] 1.4 Update `docs/faq-and-troubleshooting.md` and `docs/architecture.md`; verify that the manual steps remain only for older leftovers
- [x] 1.5 In a throwaway `HERMES_HOME`, retire a real job, date it back 8 days and run the cleanup; verify that job, output and script are gone and an unrelated job remains
- [x] 1.6 Run the full test suite, `tests/e2e_failover.py` and `openspec validate --all --strict`; verify all three pass
