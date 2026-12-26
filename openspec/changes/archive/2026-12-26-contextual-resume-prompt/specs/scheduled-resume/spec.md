# Spec Delta

## MODIFIED Requirements

### Requirement: Resume when any route is usable
When at least one configured route is usable, the plugin SHALL mark the session as resumed and then start a new Hermes process that continues it with the resume message. If no routes can be read, it SHALL check the halted provider alone.

#### Scenario: Fallback provider open
- **WHEN** the job fires while the primary is closed and a fallback route is usable
- **THEN** the session is resumed once and the outcome is `resumed`

#### Scenario: Limit hit again after resuming
- **WHEN** the resumed session halts with every route closed
- **THEN** a new resume is scheduled, with no limit on how often this repeats

## ADDED Requirements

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
