# Tasks

- [x] 1.1 Remember a halt that is left to Hermes, forget it after a success, and schedule the resume when the turn fails; verify each scenario of `provider-failover` with a test
- [x] 1.2 Store failed fallbacks in the marker and ignore them in the job; verify that no attempt is used while the halted provider is closed, and that a new halt considers them again
- [x] 1.3 Name them in the status and the notification; verify the text
- [x] 1.4 Extend `tests/e2e_failover.py` with a fallback that is not set up and one that answers 401; verify that both sessions get a resume
- [x] 1.5 Replace the known limitation in the documentation, add the hook where hooks are listed, and set the version to 0.5.0; verify with `hermes plugins doctor` and a search for the old text
- [x] 1.6 Run the full test suite, `tests/e2e_failover.py` and `openspec validate --all --strict`; verify all three pass
