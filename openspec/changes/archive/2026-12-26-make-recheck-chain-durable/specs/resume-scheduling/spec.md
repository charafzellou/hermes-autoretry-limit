# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: One-shot cron job`
- TO: `### Requirement: Recurring cron job`

## MODIFIED Requirements

### Requirement: Recurring cron job
In wait mode, the plugin SHALL create one job through the `hermes cron create` CLI that repeats every hour without a run limit. One of its runs SHALL fall 60 seconds after the planned resume time, rounded up to a whole minute. The job SHALL run its own generated script without an agent call and deliver output and failures locally. Its name SHALL include the fire time.

#### Scenario: Resume planned for 03:00 UTC
- **WHEN** a resume is planned for 03:00:00 UTC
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

### Requirement: Pending-resume marker
After scheduling, the plugin SHALL store a marker for the session with its provider, detection source, mode, reset time, fire time, job id, job name, scheduling time and platform. The job named in the marker SHALL be the only one that may resume the session. A missing or corrupt marker SHALL mean no resume is pending.

#### Scenario: Resume scheduled
- **WHEN** the cron job is created
- **THEN** the session's marker holds the job id, job name and fire time

#### Scenario: Scheduling fails
- **WHEN** `hermes cron create` fails, cannot run or exceeds 30 seconds
- **THEN** the failure is logged, the session's marker is left as it was and the next halt tries again

#### Scenario: New halt while checks are repeating
- **WHEN** a session halts again after its fire time has passed and a new job is created
- **THEN** the marker names the new job and the old job no longer resumes the session
