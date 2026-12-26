# Design

## Context

`state.py` writes with `write_text`, and each update reads, changes and writes a whole file. The resume job and the hooks run in different processes. `state.py` uses only the standard library so that it also loads outside Hermes.

## Goals / Non-Goals

**Goals:** safe updates on Windows, macOS and Linux without a new dependency.

**Non-Goals:** network file systems, and replacing the files with a database.

## Decisions

**Write to a temporary file, then `os.replace`.** The temporary file is in the same folder and has a unique name that does not end in `.json`, so it is never taken for a marker. On Windows a replace or a read can fail while another process uses the file, so both are retried briefly. Without the retry, a failed read would look like a missing marker and retire a waiting job.

**One lock for the whole folder,** taken through the operating system (`fcntl` or `msvcrt`), which releases it when a process ends.
- *A lock file that is created and deleted* was rejected: a crash would leave it behind.
- *Hermes's own file helpers* were rejected: they are internal, and `state.py` must load without Hermes.

**A single `update_marker` function** reads, checks the owner and writes under the lock. Every place that changes an existing marker uses it, and jobs delete only their own marker. A job whose marker is gone when it is about to launch ends as `obsolete`.

**Successful calls stay cheap.** The hook that runs after each one takes the lock only when there is a marker to delete or a record to clear.

## Risks / Trade-offs

- [Writing without the lock after 2 seconds can still lose an update] → Same as today, and better than blocking a Hermes turn.
- [A process running an older plugin version ignores the lock] → Only until sessions are restarted after the update.

## Verification

- With the lock removed, with in-place writes and without the owner check, the new tests fail. With the change, 5 repeated runs passed on Python 3.11 and on 3.14.
- `tests/e2e_failover.py` failed at random on its second-credential case. The committed version 0.4.0 lost hooks in the same way, so this change is not the cause. A new Hermes home installs default plugins in the background, and each install reloads all plugins while a turn may be running. The test homes now turn that off (`security.allow_lazy_installs: false`), and the case passed 12 times in a row. The Copilot case now installs Hermes's `github-copilot` plugin explicitly and fails instead of being skipped. All four cases then passed 3 times in a row.
- Not run: Windows, where the lock and the retries take a different path. The GitHub tests from `add-ci-test-matrix` cover it.
