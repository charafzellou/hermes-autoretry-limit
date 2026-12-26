# Spec Delta

## MODIFIED Requirements

### Requirement: Pending-resume marker
After scheduling, the plugin SHALL store a marker for the session with its provider, detection source, mode, reset time, fire time, job id, job name, scheduling time and platform. The job named in the marker SHALL be the only one that may resume the session. A missing or corrupt marker SHALL mean no resume is pending.

#### Scenario: Resume scheduled
- **WHEN** the cron job is created
- **THEN** the session's marker holds the job id, job name and fire time

#### Scenario: Scheduling fails
- **WHEN** `hermes cron create` fails twice in a row and the session has no marker
- **THEN** the failure is logged and a marker without a job is stored for a later try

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

## ADDED Requirements

### Requirement: Failed scheduling is retried
While a marker has no job, the plugin SHALL try to create it when Hermes loads the plugin and after provider calls in any session, at most once every 5 minutes for each session. The planned resume time SHALL be kept, or be the current time if it has passed. A retry SHALL NOT delay the Hermes turn that triggered it.

#### Scenario: Scheduling works again
- **WHEN** another session makes a call after the cause of the failure is gone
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
