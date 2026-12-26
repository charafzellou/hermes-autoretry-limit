# Design

## Context

Markers and halt records hold everything this command shows. A job repeats at the same minute of every hour, so its next run can be worked out from the marker's fire time.

## Goals / Non-Goals

**Goals:** answer "what is it waiting for, and until when?" in one command.

**Non-Goals:** a live dashboard.

## Decisions

**Read files only.** The command works offline and at once. Reading Hermes's job store was rejected, because its format is internal.

**Full session IDs,** one block per session, so that an ID can be copied into `cancel` or `hermes --resume`.

**One function gathers the data and another prints it,** so that tests check facts rather than layout.

## Risks / Trade-offs

- [A job removed by hand is still shown as waiting] → The output ends with a pointer to `hermes cron status` and `hermes cron list`.
- [An attempt killed by Hermes looks as if it were running until 55 minutes have passed] → The same rule as the `busy` outcome, so status and behaviour agree.
