# Proposal

## Why

Several Hermes processes read and write the plugin's state files without coordination. Two sessions that halt together can lose one provider's record, a reader can see a half-written file, and an update can bring back a marker the user's own progress had just deleted.

## What Changes

- State files are replaced in one step, so readers see either the old or the new version.
- Changes to state files happen one at a time across processes.
- Updating a marker that has been deleted or taken over by a newer job no longer recreates or overwrites it.

Out of scope: changing the file formats or locations.

## Capabilities

### New Capabilities

- `shared-state`: how the plugin's state files behave when several processes use them.

### Modified Capabilities

None.

## Impact

- Code: `state.py`, the places in `__init__.py` that update markers, and their tests.
- Files: a lock file in `state/`, and short-lived temporary files.
- Docs: `docs/architecture.md` and `docs/limitations.md`.
- Tests: `tests/e2e_failover.py` no longer lets new test homes download plugins, which made it fail at random.
- The changes after this one add more state, so they build on it.
