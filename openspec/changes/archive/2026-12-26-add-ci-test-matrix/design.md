# Design

## Context

The unit tests use only pytest and the standard library. The 111 current tests pass on macOS with Python 3.11 and 3.14. The helper scripts build Hermes's path from `%LOCALAPPDATA%`. On this Mac, the Python inside the Hermes app can import Hermes without any path set.

## Goals / Non-Goals

**Goals:** catch breakage on each system before release, with no secrets and little upkeep.

**Non-Goals:** testing against real providers or a real Hermes on GitHub.

## Decisions

**Six jobs: three systems, two Python versions.** Testing only the ends of Hermes's supported range (3.11 to 3.14) keeps the run short. One failing job does not cancel the others.

**Read-only access.** The workflow gets `contents: read` and no secrets, because pull requests on a public repository can run it.

**Finding Hermes.** The helper uses an importable Hermes first and falls back to the source folder of a standard install. `dryrun_schedule.py` finds the installed plugin through Hermes's own home folder.

## Risks / Trade-offs

- [The end-to-end test stays manual] → It remains the last step of every change that touches behaviour.
- [Windows or Linux may fail on the first run] → That is the purpose. Fix what it finds within this change.
