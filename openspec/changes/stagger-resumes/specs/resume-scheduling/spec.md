# Spec Delta

## MODIFIED Requirements

### Requirement: Recurring cron job
In wait mode, the plugin SHALL create one job through the `hermes cron create` CLI that repeats every hour without a run limit. One of its runs SHALL fall 60 seconds after the planned resume time, rounded up to a whole minute, or up to 55 minutes later when spacing requires it. The job SHALL run its own generated script without an agent call and deliver output and failures locally. Its name SHALL include the fire time.

#### Scenario: Resume planned for 03:00 UTC
- **WHEN** a resume is planned for 03:00:00 UTC and no other session is waiting
- **THEN** a job is created that runs at minute 01 of every hour, including 03:01 UTC

#### Scenario: Time zone with a half-hour offset
- **WHEN** the Hermes profile uses a time zone offset by 30 minutes from UTC
- **THEN** the job still runs at the planned UTC minute

#### Scenario: Hermes configuration readable from the job
- **WHEN** the job runs under Hermes's cron scheduler
- **THEN** it can read the configured routes and usage windows

#### Scenario: Session id with unsafe characters
- **WHEN** the session id contains characters other than letters, digits, `-` and `_`
- **THEN** they are removed from the script file name and job name, and the script still resumes the original id

## ADDED Requirements

### Requirement: Space between resumes
The plugin SHALL give a new job the first minute of the hour, counted from its earliest possible run in steps of 5 minutes, that is at least 5 minutes from the minute of every other waiting session's job. If no such minute exists, it SHALL use the earliest possible run.

#### Scenario: Three sessions halted by one limit
- **WHEN** three sessions halt one after another and the provider reopens at 03:00 UTC
- **THEN** their first useful runs are at 03:01, 03:06 and 03:11 UTC

#### Scenario: Slots across the hour
- **WHEN** a session's earliest run is at 03:58 UTC and another job runs at minute 59
- **THEN** the new job's first useful run is at 04:08 UTC

#### Scenario: Two sessions halt at the same moment
- **WHEN** two processes schedule a resume at the same time
- **THEN** they get different minutes

#### Scenario: Every slot taken
- **WHEN** no minute is at least 5 minutes from all others
- **THEN** the job is scheduled at its earliest possible run

#### Scenario: Window used up by an earlier session
- **WHEN** the first resumed session uses up the window before the second session's run
- **THEN** the second run ends as `hop` and uses no attempt
