# Spec Delta

## ADDED Requirements

### Requirement: Show scheduling problems
The status SHALL mark a session whose job could not be created yet, and a session that was scheduled while no scheduler was running, and SHALL name the command that helps.

#### Scenario: No job yet
- **WHEN** a waiting session's marker has no job
- **THEN** the status says that scheduling failed and will be tried again

#### Scenario: Scheduler was not running
- **WHEN** a session was scheduled while no scheduler was running
- **THEN** the status says so and points to `hermes cron status`
