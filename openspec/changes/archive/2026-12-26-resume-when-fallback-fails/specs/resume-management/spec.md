# Spec Delta

## ADDED Requirements

### Requirement: Show fallbacks that failed
The status SHALL name the fallbacks that failed to take over when a waiting session halted.

#### Scenario: Fallback not set up
- **WHEN** a session waits because `copilot/gpt-5` could not take over
- **THEN** its entry names `copilot/gpt-5`
