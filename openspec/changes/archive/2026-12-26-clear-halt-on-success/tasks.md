# Tasks

- [x] 1.1 Store the recording time in `state.py`, still reading plain-number entries; verify with tests for both formats, expiry and a repeated halt
- [x] 1.2 Add a function in `state.py` that removes a provider's record only when the call began after it was recorded or is the halted request itself, and writes only on removal; verify with tests for older calls, a missing start time and other providers' records
- [x] 1.3 Call it from `on_post_api_request`, independently of the marker clean-up so that a failure in one does not skip the other; verify with hook tests, including provider aliases and a Copilot bench
- [x] 1.4 Update `docs/limitations.md`, `docs/architecture.md` and `docs/how-it-works.md`; verify that no text says a success leaves the record in place
- [x] 1.5 Run the full test suite, `tests/e2e_failover.py` and `openspec validate --all --strict`
