# resume-management Specification

## Purpose
Let the user see and control the sessions that are waiting to resume, through the `hermes autoretry` command.

## Requirements

### Requirement: Cancel a pending resume
`hermes autoretry cancel <session>` SHALL cancel the pending resume of the session whose ID equals or uniquely begins with the given text, and SHALL print the session's full ID. The session's job SHALL NOT start it afterwards.

#### Scenario: Cancel by the beginning of the ID
- **WHEN** exactly one waiting session's ID begins with the given text
- **THEN** its resume is cancelled and its job retires at its next run

#### Scenario: Several sessions match
- **WHEN** the text matches more than one waiting session
- **THEN** nothing is cancelled, the matching IDs are listed and the command fails

#### Scenario: No session matches
- **WHEN** no waiting session matches
- **THEN** the command says so and fails

#### Scenario: Resume already running
- **WHEN** the session's resume is running at that moment
- **THEN** it is not interrupted, the command says so, and there are no more attempts

#### Scenario: Session halts again later
- **WHEN** a cancelled session is continued by the user and hits a limit again
- **THEN** a new resume is scheduled as usual

### Requirement: Cancel all pending resumes
`hermes autoretry cancel --all` SHALL cancel the pending resume of every session and print how many were cancelled. It SHALL leave the provider halt records in place.

#### Scenario: Several sessions waiting
- **WHEN** three sessions are waiting and the user cancels all
- **THEN** all three are cancelled

#### Scenario: Nothing waiting
- **WHEN** no session is waiting
- **THEN** the command reports zero and succeeds

### Requirement: Show waiting sessions
`hermes autoretry status` SHALL list every session with a pending resume, soonest first. Each entry SHALL show the session ID, the provider that halted, the time of the halt, the next check, the attempts used out of the maximum, and whether the session is waiting, being checked every hour or being resumed. Times SHALL be local.

#### Scenario: Waiting for a reset
- **WHEN** a session halted at 14:05 and its first useful check is at 17:01
- **THEN** it is shown as waiting, with 17:01 as the next check and 0 of 3 attempts

#### Scenario: Reset passed but providers still closed
- **WHEN** a session's first check has passed without an open provider
- **THEN** it is shown as checked every hour, with the time of the next hourly run

#### Scenario: Resume running
- **WHEN** an attempt has started and has not reported its end
- **THEN** the session is shown as being resumed, with that attempt counted

#### Scenario: Next check unknown
- **WHEN** a marker has no readable fire time, or its one-shot job from an earlier version is already due
- **THEN** the next check is shown as unknown and the session is listed last

#### Scenario: Nothing waiting
- **WHEN** no session is waiting
- **THEN** the command says so and succeeds

### Requirement: Show closed providers
The status SHALL list each provider with an unexpired halt record and its local reopening time.

#### Scenario: One provider closed
- **WHEN** `anthropic` has a halt record that ends at 17:00
- **THEN** `anthropic` is listed with 17:00

### Requirement: Status changes nothing
The status command SHALL NOT change any file or contact a provider, and an unreadable marker SHALL NOT stop it from showing the others.

#### Scenario: Corrupt marker
- **WHEN** one marker is corrupt and another is valid
- **THEN** the valid session is shown

### Requirement: Show scheduling problems
The status SHALL mark a session whose job could not be created yet, and a session that was scheduled while no scheduler was running, and SHALL name the command that helps.

#### Scenario: No job yet
- **WHEN** a waiting session's marker has no job
- **THEN** the status says that scheduling failed and will be tried again

#### Scenario: Scheduler was not running
- **WHEN** a session was scheduled while no scheduler was running
- **THEN** the status says so and points to `hermes cron status`

### Requirement: Show fallbacks that failed
The status SHALL name the fallbacks that failed to take over when a waiting session halted.

#### Scenario: Fallback not set up
- **WHEN** a session waits because `copilot/gpt-5` could not take over
- **THEN** its entry names `copilot/gpt-5`
