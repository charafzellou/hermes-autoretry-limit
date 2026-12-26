# Spec Delta

## ADDED Requirements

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
