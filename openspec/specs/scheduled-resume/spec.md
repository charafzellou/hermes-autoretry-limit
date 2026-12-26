# scheduled-resume Specification

## Purpose
Define what happens when a scheduled resume job fires: resume the session if a provider is usable, check again later if not, and never resume twice or fail silently.

## Requirements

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

### Requirement: Resume when any route is usable
When at least one configured route is usable, the plugin SHALL record a new attempt in the marker and then start a new Hermes process that continues the session with the resume message. If no routes can be read, it SHALL check the halted provider alone.

#### Scenario: Fallback provider open
- **WHEN** the job fires while the primary is closed and a fallback route is usable
- **THEN** the session is resumed and, if the process succeeds, the marker is deleted and the outcome is `resumed`

#### Scenario: Limit hit again after resuming
- **WHEN** the resumed session halts with every route closed and a new job is created
- **THEN** the new job owns the session with no attempts counted, the current job retires, and there is no limit on how often this repeats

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

### Requirement: Resume message
The resume message SHALL state that a usage limit interrupted the session and that it was resumed automatically, with the local date, time and UTC offset of both events. It SHALL say that the user's last request still stands. It SHALL ask the model to check the current state of files and running processes before continuing, not to repeat finished work, and to say so and stop if the task was already complete.

#### Scenario: Session resumed after a reset
- **WHEN** a session that stopped at 14:05 is resumed at 17:01
- **THEN** the message contains both times and the instructions

#### Scenario: Hermes closed the halted turn with a notice
- **WHEN** the conversation ends with Hermes's notice asking the user to send the request again
- **THEN** the message says that the request still stands despite that notice

#### Scenario: Interruption time unknown
- **WHEN** the marker has no readable scheduling time
- **THEN** the message leaves out the interruption time and the session is still resumed

#### Scenario: Session halted more than once
- **WHEN** a resumed session halts again and is resumed later
- **THEN** the message gives the time of the latest interruption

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

### Requirement: Old resumes expire
When a job fires and more than the maximum wait plus 2 hours has passed since the halt, the plugin SHALL NOT start the session. It SHALL delete the marker, print the manual resume command and retire the job (outcome `expired`).

#### Scenario: Computer off for weeks
- **WHEN** a job first runs again 40 days after the halt and the setting is not changed
- **THEN** the outcome is `expired` and no session is started

#### Scenario: First check after a full month
- **WHEN** a provider reopens 31 days after the halt and the job runs 2 minutes later
- **THEN** the resume has not expired

#### Scenario: Setting lowered while waiting
- **WHEN** the user sets `max_wait_hours` to 24 and a session has waited 30 hours
- **THEN** its next run ends as `expired`

#### Scenario: Halt time unknown
- **WHEN** the marker has no readable halt time
- **THEN** the resume does not expire

### Requirement: Ignore fallbacks that failed
A job SHALL NOT count a route as open if that route failed to take over when its session halted. A new halt SHALL consider all routes again.

#### Scenario: Only the failed fallback seems open
- **WHEN** the job fires, the halted provider is still closed and the only other route failed at the halt
- **THEN** the outcome is `hop` and no attempt is used

#### Scenario: Halted provider reopens
- **WHEN** the job fires after the halted provider has reopened
- **THEN** the session is resumed
