# Spec Delta

## ADDED Requirements

### Requirement: Success lifts the bench
A successful Copilot call that is newer than the bench SHALL lift the bench, under any of Copilot's aliases.

#### Scenario: Allowance raised during the month
- **WHEN** Copilot is benched, is used as the primary provider and answers successfully
- **THEN** the bench is lifted and later fallback walks may try Copilot

#### Scenario: Only some models still answer
- **WHEN** the bench was lifted by one model and another model then returns `quota_exceeded`
- **THEN** Copilot is benched again after that one failed call
