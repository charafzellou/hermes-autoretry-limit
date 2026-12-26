# Spec Delta

## MODIFIED Requirements

### Requirement: Skip jobs that no longer apply
A fired job SHALL do nothing when the session has no marker, was already resumed or is owned by a different job (outcome `obsolete`), or when it fires more than 120 seconds before the marker's fire time (outcome `early`).

#### Scenario: Session already progressed
- **WHEN** the job fires and the session's marker is gone
- **THEN** the outcome is `obsolete` and no session is started

#### Scenario: Duplicate job
- **WHEN** a second job fires after the session was resumed
- **THEN** the outcome is `obsolete`

#### Scenario: Superseded job
- **WHEN** a job fires and the marker names a newer job
- **THEN** the outcome is `obsolete` and no session is started

#### Scenario: Job fires while its marker is being written
- **WHEN** a new job fires just before its marker is stored
- **THEN** it looks for the marker again after a short wait and does not retire

#### Scenario: Hourly run before the reset
- **WHEN** the job fires an hour before the marker's fire time
- **THEN** the outcome is `early`, no session is started and the job keeps repeating

### Requirement: Check again while everything is closed
When no route is usable, the plugin SHALL NOT start the session, and the same job SHALL check again an hour later (outcome `hop`). Continued checking SHALL NOT depend on the current check creating a job, updating the marker or finishing successfully.

#### Scenario: All routes still closed
- **WHEN** the job fires and every route is closed
- **THEN** no new job is created and the same job checks again an hour later

#### Scenario: Next check cannot be scheduled
- **WHEN** `hermes cron create` is failing while a session is waiting
- **THEN** the session's hourly checks continue

#### Scenario: A check crashes
- **WHEN** a check ends with an unexpected error or is killed before it starts a resume
- **THEN** the job checks again an hour later

#### Scenario: Job from the previous version
- **WHEN** a one-shot job created by the previous version fires and every route is closed
- **THEN** an hourly job is created for the session and takes over the marker

## ADDED Requirements

### Requirement: Finished jobs retire themselves
A job SHALL stop repeating when its outcome is `obsolete` or when it starts a resume. Retiring SHALL NOT interrupt the current run or delete its saved output. If retiring fails, the job SHALL try again at its next run.

#### Scenario: Resume started
- **WHEN** a job finds a usable route
- **THEN** the job retires, the resumed session runs to its end and no later run starts it again

#### Scenario: Session progressed on its own
- **WHEN** the job fires and the session's marker is gone
- **THEN** the job retires

#### Scenario: Retiring fails
- **WHEN** the job cannot be retired after a resume has started
- **THEN** its next run ends as `obsolete` and tries to retire again
