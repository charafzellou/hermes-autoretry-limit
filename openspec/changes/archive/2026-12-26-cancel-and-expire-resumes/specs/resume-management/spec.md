# Spec Delta

## ADDED Requirements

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
