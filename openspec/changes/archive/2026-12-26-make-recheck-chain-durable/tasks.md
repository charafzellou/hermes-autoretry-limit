# Tasks

## 1. Hourly job

- [x] 1.1 Create the recurring job in `schedule.py` (UTC minute rounded up, no run limit, script per job carrying its job name) and return its id and name; verify with command-shape, rounding and script-content tests in `tests/test_schedule.py`
- [x] 1.2 Store the job name and rounded fire time in the marker, leaving an existing marker untouched when creation fails; verify in `tests/test_hooks.py`
- [x] 1.3 Update the scheduling sections of `docs/how-it-works.md`, `docs/architecture.md` and `plugin.yaml`; verify that no text still describes a one-shot job

## 2. Checks that continue

- [x] 2.1 Make a closed check return `hop` without creating a job or writing the marker; verify with a test in which `cron create` always fails
- [x] 2.2 End as `obsolete` when the marker names another job, and convert jobs from the previous version; verify both with tests, including a failed conversion
- [x] 2.3 Correct the generated script's text and the `HOP_MINUTES` comment, which wrongly say every run lasts seconds; verify by reading the generated script
- [x] 2.4 Update the 55-minute text in `README.md`, `docs/limitations.md`, `docs/faq-and-troubleshooting.md` and `docs/how-it-works.md`; verify with a search for `55`

## 3. Retiring jobs

- [x] 3.1 Retire the job on `obsolete` and just before launching a resume, continuing if retiring fails; verify call order and failure handling with tests
- [x] 3.2 Document retired jobs, leftover scripts and manual removal in `docs/faq-and-troubleshooting.md`; verify the commands against `hermes cron --help`

## 4. Integration

- [x] 4.1 Update `tests/e2e_failover.py` for the new script names and run it on macOS in its throwaway `HERMES_HOME`; verify it ends with `E2E OK`
- [x] 4.2 In a throwaway `HERMES_HOME`, run the real job through `hermes cron tick`: a closed check followed by another run of the same job, a crashed check followed by another run, then a resume that completes while its job retires; record the results in `design.md`
- [x] 4.3 Run the full test suite and `openspec validate --all --strict`; verify both pass
