# resume-scheduling Specification

## Purpose
Queue one durable Hermes cron job that resumes a halted session when a provider reopens, avoid duplicates, and cancel the resume when the session progresses on its own.

## Requirements

### Requirement: Act only on the plugin's own halts
The plugin SHALL schedule a resume only for an error reported with reason `billing` for a provider whose halt it detected within the previous 60 seconds. Each detected halt SHALL be used at most once.

#### Scenario: Genuine billing error
- **WHEN** Hermes reports a `billing` error that the plugin did not classify as a halt
- **THEN** nothing is recorded or scheduled

#### Scenario: Different final reason
- **WHEN** the plugin detected a halt but Hermes reports the error as `rate_limit`
- **THEN** nothing is scheduled

#### Scenario: Missing session id
- **WHEN** the error report has no session id
- **THEN** the provider halt is recorded, a warning is logged and nothing is scheduled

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

### Requirement: One pending resume per session
The plugin SHALL NOT schedule another resume for a session while its pending resume's fire time is in the future. Once that time has passed, a new halt SHALL schedule a new resume.

#### Scenario: Second halt while waiting
- **WHEN** the session halts again before its resume fires
- **THEN** no second job is created

#### Scenario: Halt after the resume time
- **WHEN** the session halts again after the scheduled time has passed
- **THEN** a new resume is scheduled

### Requirement: Progress cancels the resume
After any successful provider call in a session, the plugin SHALL delete that session's marker so that a queued job does nothing when it fires, unless the call was made by the resume attempt that the marker's own job started. The cron job itself SHALL be left in place.

#### Scenario: Session continues before the reset
- **WHEN** a call succeeds in a session with a pending resume
- **THEN** the marker is deleted and the queued job later ends as `obsolete`

#### Scenario: Call made by the resume attempt
- **WHEN** a call succeeds in the turn that the session's own job started, even if Hermes runs it in an already running backend
- **THEN** the marker is kept until that attempt ends

#### Scenario: User continues the session during an attempt
- **WHEN** a call succeeds in another turn of the same session while an attempt is running
- **THEN** the marker is deleted and the attempt is not repeated

### Requirement: Scheduling fails open
Errors in the plugin's observer hooks SHALL be logged and SHALL NOT reach Hermes.

#### Scenario: State directory not writable
- **WHEN** recording a halt raises an error
- **THEN** the error is logged and the Hermes turn is unaffected
