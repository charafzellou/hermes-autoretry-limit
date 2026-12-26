# Spec Delta

## MODIFIED Requirements

### Requirement: Resume when any route is usable
When at least one configured route is usable, the plugin SHALL record a new attempt in the marker and then start a new Hermes process that continues the session with the resume message. If no routes can be read, it SHALL check the halted provider alone.

#### Scenario: Fallback provider open
- **WHEN** the job fires while the primary is closed and a fallback route is usable
- **THEN** the session is resumed and, if the process succeeds, the marker is deleted and the outcome is `resumed`

#### Scenario: Limit hit again after resuming
- **WHEN** the resumed session halts with every route closed and a new job is created
- **THEN** the new job owns the session with no attempts counted, the current job retires, and there is no limit on how often this repeats

### Requirement: Failures are visible
When the resumed process exits with an error, the plugin SHALL print its error output, its exit code and the command `hermes --resume <session_id>`, and SHALL say whether another attempt will follow (outcome `resume_failed`). The generated script SHALL print the outcome and exit successfully even after an unexpected error.

#### Scenario: Resume process fails
- **WHEN** the resumed Hermes process exits with a non-zero code
- **THEN** the manual resume command is printed and the outcome is `resume_failed`

#### Scenario: Plugin cannot be loaded
- **WHEN** the generated script fails to load the plugin
- **THEN** it prints the error and the manual resume command, and the cron run still succeeds

### Requirement: Finished jobs retire themselves
A job SHALL stop repeating when its outcome is `obsolete`, when its resume succeeds or when no attempts are left. Retiring SHALL NOT interrupt the current run or delete its saved output. If retiring fails, the job SHALL try again at its next run.

#### Scenario: Resume started
- **WHEN** a job finds a usable route and starts a resume
- **THEN** the job stays scheduled until that attempt has ended

#### Scenario: Resume succeeded
- **WHEN** the resumed process exits successfully
- **THEN** the job retires and no later run starts the session again

#### Scenario: Session progressed on its own
- **WHEN** the job fires and the session's marker is gone
- **THEN** the job retires

#### Scenario: Retiring fails
- **WHEN** the job cannot be retired after a successful resume
- **THEN** its next run ends as `obsolete` and tries to retire again

## ADDED Requirements

### Requirement: Failed resumes are retried
When a resume attempt fails or is killed, the same job SHALL try again at a later hourly run, up to 3 attempts for each halt. An attempt SHALL be counted before its process starts. Runs that find every route closed SHALL NOT count.

#### Scenario: Resume process fails once
- **WHEN** the first attempt exits with an error and a route is usable at the next hourly run
- **THEN** the session is resumed again

#### Scenario: Attempt killed at the time limit
- **WHEN** Hermes kills the job's run while the resumed session is working
- **THEN** a later hourly run starts the next attempt

#### Scenario: Third attempt fails
- **WHEN** the third attempt exits with an error
- **THEN** the job retires and prints the manual resume command

#### Scenario: Third attempt killed
- **WHEN** the third attempt was killed before it could report
- **THEN** the next run starts no session, prints the manual resume command, retires the job and ends as `gave_up`

#### Scenario: Message of a repeated attempt
- **WHEN** a second or third attempt starts
- **THEN** the resume message also says that the previous automatic attempt was cut off

#### Scenario: Job from an earlier version
- **WHEN** a one-shot job without a job name starts a resume that fails
- **THEN** it is not retried and the manual resume command is printed

#### Scenario: User continues after a killed attempt
- **WHEN** the user continues the session before the next attempt and a call succeeds
- **THEN** there are no more attempts

### Requirement: One attempt at a time
A job SHALL NOT start an attempt while an earlier one that has not reported its end started less than 55 minutes ago (outcome `busy`).

#### Scenario: Gateway restarted during an attempt
- **WHEN** the job fires again 20 minutes after an attempt that has not reported its end
- **THEN** the outcome is `busy`, no session is started and the job keeps repeating
