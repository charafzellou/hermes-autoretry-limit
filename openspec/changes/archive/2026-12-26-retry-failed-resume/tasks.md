# Tasks

## 1. Keep the marker during an attempt

- [x] 1.1 Recognise the resume turn by its message in a `pre_llm_call` hook, and keep the marker in `on_post_api_request` for calls from that turn; verify with tests for the job's own calls, another turn and another session

## 2. Attempts

- [x] 2.1 Count the attempt in the marker before launching, and handle the end of the process as in the design table; verify each row with a test
- [x] 2.2 End as `busy` while an unfinished attempt is under 55 minutes old, and as `gave_up` when a third attempt never reported; verify with tests, including that closed checks do not count
- [x] 2.3 Retire only on success, `obsolete`, `gave_up` or the third failure, and leave unnamed one-shot jobs without retries; verify with tests
- [x] 2.4 Mention the cut-off attempt in the resume message from the second attempt; verify the text of the first and second attempts

## 3. Documentation

- [x] 3.1 Update the resume, retiring and marker text in `README.md`, `docs/how-it-works.md` and `docs/architecture.md`; verify against the design table
- [x] 3.2 Document the attempt limit, the `busy` and `gave_up` outcomes and `cron.script_timeout_seconds` in `docs/limitations.md` and `docs/faq-and-troubleshooting.md`; verify the setting's name in Hermes

## 4. Integration

- [x] 4.1 In a throwaway `HERMES_HOME` with a short script time limit, use `hermes cron tick` to run an attempt killed after a successful call, then a successful retry; record the results in `design.md`
- [x] 4.2 In the same setup, run three failing attempts and confirm that the job retires and no fourth starts; record the results in `design.md`
- [x] 4.3 Run the full test suite, `tests/e2e_failover.py` and `openspec validate --all --strict`
