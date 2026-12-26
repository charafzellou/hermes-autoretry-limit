# Tasks

- [x] 1.1 Choose the minute from the waiting sessions' markers and open reservations; verify with tests for three sessions, the hour boundary, a full hour and a session that schedules again
- [x] 1.2 Reserve the minute under the state lock and drop old reservations; verify with real parallel processes that two sessions get different minutes
- [x] 1.3 Check that a run after the window has closed again ends as `hop` without counting an attempt; verify with a test
- [x] 1.4 Replace the section on simultaneous resumes in `docs/limitations.md` and update `docs/how-it-works.md`; verify the example times against the tests
- [x] 1.5 Extend `tests/e2e_failover.py` with two sessions halted by the same limit; verify that their jobs have minutes at least 5 apart
- [x] 1.6 Run the full test suite, `tests/e2e_failover.py` and `openspec validate --all --strict`; verify all three pass
