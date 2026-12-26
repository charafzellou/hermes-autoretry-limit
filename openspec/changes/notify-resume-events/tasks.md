# Tasks

## 1. Sending

- [ ] 1.1 Add `notify.py` with the desktop command for each system, `hermes send` and `off`; verify the exact commands, text with quotes and special characters, a missing tool and the time limit
- [ ] 1.2 Read the `notify` setting on each use; verify the default, `off` and a platform

## 2. Events

- [ ] 2.1 Announce waiting, a missing scheduler and failed scheduling from the hooks without delaying them; verify with tests
- [ ] 2.2 Announce a finished resume and each way a session is given up; verify with one test per outcome, including that `hop`, `early`, `busy` and repeated attempts send nothing

## 3. Documentation and integration

- [ ] 3.1 Document the events and the setting in the four documentation files; verify the setting command as written
- [ ] 3.2 Set `notify` to `off` in the throwaway homes of `tests/e2e_failover.py`; verify that a run shows no notifications
- [ ] 3.3 Run the full test suite, `tests/e2e_failover.py` and `openspec validate --all --strict`; verify all three pass
- [ ] 3.4 User check: one real notification on macOS and one on Windows appear and read well
