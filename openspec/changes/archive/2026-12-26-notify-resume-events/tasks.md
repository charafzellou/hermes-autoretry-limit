# Tasks

## 1. Sending

- [x] 1.1 Add `notify.py` with the desktop command for each system, `hermes send` and `off`; verify the exact commands, text with quotes and special characters, a missing tool and the time limit
- [x] 1.2 Read the `notify` setting on each use; verify the default, `off` and a platform

## 2. Events

- [x] 2.1 Announce waiting, a missing scheduler and failed scheduling from the hooks without delaying them; verify with tests
- [x] 2.2 Announce a finished resume and each way a session is given up; verify with one test per outcome, including that `hop`, `early`, `busy` and repeated attempts send nothing

## 3. Documentation and integration

- [x] 3.1 Document the events and the setting in the four documentation files; verify the setting command as written
- [x] 3.2 Set `notify` to `off` in the throwaway homes of `tests/e2e_failover.py`; verify that a run shows no notifications
- [x] 3.3 Run the full test suite, `tests/e2e_failover.py` and `openspec validate --all --strict`; verify all three pass
- [x] 3.4 A real notification is displayed on macOS (confirmed in the system log)
- [ ] 3.5 A real notification is displayed on Windows. Not done: archived without it by the user's decision on 26 December 2026
