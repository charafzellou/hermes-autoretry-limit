# Tasks

- [x] 1.1 Write state files through a temporary file and `os.replace`, with short retries; verify that a failed write leaves the old file intact and that no temporary file is read as a marker
- [x] 1.2 Add the folder lock with the 2-second limit; verify with real parallel processes that no halt record is lost, and that a killed holder releases it
- [x] 1.3 Add `update_marker` and use it for every marker update in `__init__.py`; verify that a deleted marker and a newer job's marker are left alone
- [x] 1.4 Update `docs/architecture.md`; verify that it lists the lock file
- [x] 1.5 Run the full test suite, `tests/e2e_failover.py` and `openspec validate --all --strict`; verify all three pass
