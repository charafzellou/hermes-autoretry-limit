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

### Requirement: Pending-resume marker
After scheduling, the plugin SHALL store a marker for the session with its provider, detection source, mode, reset time, fire time, job id, job name, scheduling time and platform. The job named in the marker SHALL be the only one that may resume the session. A missing or corrupt marker SHALL mean no resume is pending.

#### Scenario: Resume scheduled
- **WHEN** the cron job is created
- **THEN** the session's marker holds the job id, job name and fire time

#### Scenario: Scheduling fails
- **WHEN** `hermes cron create` fails twice in a row and the session has no marker
- **THEN** the failure and its reason are logged and a marker without a job is stored for a later try

#### Scenario: Scheduling takes too long
- **WHEN** `hermes cron create` takes longer than 30 seconds
- **THEN** it is not repeated at once, a marker without a job is stored, and a job that was created after all retires without resuming

#### Scenario: Scheduling fails while an older job is checking
- **WHEN** `hermes cron create` fails twice in a row and the session's marker names an older job
- **THEN** the marker is left as it was and the older job continues

#### Scenario: New halt while checks are repeating
- **WHEN** a session halts again after its fire time has passed and a new job is created
- **THEN** the marker names the new job and the old job no longer resumes the session

### Requirement: One pending resume per session
The plugin SHALL NOT schedule another resume for a session while its marker names a job whose fire time is in the future. Once that time has passed, or while the marker has no job, a new halt SHALL schedule a new resume.

#### Scenario: Second halt while waiting
- **WHEN** the session halts again before its resume fires
- **THEN** no second job is created

#### Scenario: Halt after the resume time
- **WHEN** the session halts again after the scheduled time has passed
- **THEN** a new resume is scheduled

#### Scenario: Halt while no job exists
- **WHEN** the session halts again and its marker has no job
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

### Requirement: Maximum wait
The plugin SHALL NOT schedule a resume planned further away than the maximum wait, and SHALL log the manual resume command instead. The maximum SHALL be the plugin setting `max_wait_hours`, 744 (31 days) by default. `0` SHALL mean no maximum, and an invalid value SHALL count as the default.

#### Scenario: Longest monthly reset
- **WHEN** Copilot's allowance is spent at the start of 1 December, the next reset is on 1 January and the setting is not changed
- **THEN** the resume is scheduled

#### Scenario: Reset beyond the maximum
- **WHEN** `max_wait_hours` is `48` and the earliest reopening is 7 days away
- **THEN** nothing is scheduled and the manual resume command is logged

#### Scenario: Maximum removed
- **WHEN** `max_wait_hours` is `0` and the only provider reopens in 60 days
- **THEN** the resume is scheduled

### Requirement: Failed scheduling is retried
While a marker has no job, the plugin SHALL try to create it every 5 minutes for as long as the Hermes process that saw the failure runs. Provider calls in any session SHALL start these tries again in their own process. Each session SHALL be tried at most once every 5 minutes across all processes. The planned resume time SHALL be kept, or be the current time if it has passed. A retry SHALL NOT delay the Hermes turn that triggered it.

#### Scenario: Nobody uses Hermes meanwhile
- **WHEN** the cause of the failure is gone and no further call is made
- **THEN** the still running Hermes process creates the job

#### Scenario: Process has ended
- **WHEN** the process that saw the failure has ended and another session makes a call
- **THEN** the waiting session's job is created for the original resume time

#### Scenario: Reset passed in the meantime
- **WHEN** the job can be created only after the planned resume time
- **THEN** its first useful run is within the next few minutes

#### Scenario: Two processes retry together
- **WHEN** two Hermes processes try to recover the same session
- **THEN** one job is created

#### Scenario: User continues the session first
- **WHEN** a call in the waiting session succeeds before a job exists
- **THEN** the marker is deleted and no job is created

### Requirement: Missing scheduler is reported
When Hermes reports while creating a job that no scheduler is running, the plugin SHALL log a warning that names the command to start it, and SHALL note this in the marker.

#### Scenario: Gateway not running
- **WHEN** a resume is scheduled and no gateway is running
- **THEN** the job is kept, a warning is logged and the marker notes the missing scheduler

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
