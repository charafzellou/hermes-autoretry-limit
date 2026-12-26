# Spec Delta

## ADDED Requirements

### Requirement: Maximum wait
The plugin SHALL NOT schedule a resume planned further away than the maximum wait, and SHALL log the manual resume command instead. The maximum SHALL be the plugin setting `max_wait_hours`, 192 by default. `0` SHALL mean no maximum, and an invalid value SHALL count as the default.

#### Scenario: Weekly window
- **WHEN** the earliest reopening is 7 days away and the setting is not changed
- **THEN** the resume is scheduled

#### Scenario: Monthly allowance only
- **WHEN** the only provider reopens in 20 days and the setting is not changed
- **THEN** nothing is scheduled and the manual resume command is logged

#### Scenario: Maximum removed
- **WHEN** `max_wait_hours` is `0` and the only provider reopens in 20 days
- **THEN** the resume is scheduled
