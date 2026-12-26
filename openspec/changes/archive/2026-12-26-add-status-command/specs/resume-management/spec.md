# Spec Delta

## ADDED Requirements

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
