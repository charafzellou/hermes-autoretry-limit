# Tasks

## 1. Cancel

- [ ] 1.1 Add `cli.py` with `cancel <session>` and `cancel --all`, and register it as `hermes autoretry`; verify with tests for full, partial, ambiguous and unknown IDs, a running attempt and exit codes
- [ ] 1.2 Document the commands in `README.md` and `docs/faq-and-troubleshooting.md` in place of deleting marker files; verify each command as written

## 2. Maximum wait

- [ ] 2.1 Read `max_wait_hours` with its default and handling of invalid values, and skip waits that are too long; verify with tests for 7 days, 20 days, `0` and invalid values
- [ ] 2.2 Add the `expired` outcome; verify with tests, including an unknown halt time and a lowered setting
- [ ] 2.3 Document the setting and the outcome in `docs/limitations.md`, `docs/faq-and-troubleshooting.md` and `docs/architecture.md`; verify that no text says the plugin has no settings

## 3. Integration

- [ ] 3.1 Extend `tests/e2e_failover.py`: cancel a waiting session through the real `hermes autoretry` command and confirm that its script ends as `obsolete`
- [ ] 3.2 Run the full test suite, `tests/e2e_failover.py` and `openspec validate --all --strict`; verify all three pass
