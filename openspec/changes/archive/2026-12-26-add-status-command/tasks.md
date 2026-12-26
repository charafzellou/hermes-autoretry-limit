# Tasks

- [x] 1.1 Gather waiting sessions and closed providers in `cli.py`; verify with tests for each state, the order, next-run times across an hour boundary, and a corrupt marker
- [x] 1.2 Print the status with local times; verify the output for no sessions, one session and several
- [x] 1.3 Document the command in `README.md` and `docs/faq-and-troubleshooting.md`; verify the example against real output
- [x] 1.4 Extend `tests/e2e_failover.py` to run the real command while a session waits; verify the session and provider are shown and no file has changed
- [x] 1.5 Run the full test suite, `tests/e2e_failover.py` and `openspec validate --all --strict`; verify all three pass
