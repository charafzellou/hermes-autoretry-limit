# Spec Delta

## ADDED Requirements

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
