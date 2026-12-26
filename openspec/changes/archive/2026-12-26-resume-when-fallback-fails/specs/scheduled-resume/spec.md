# Spec Delta

## ADDED Requirements

### Requirement: Ignore fallbacks that failed
A job SHALL NOT count a route as open if that route failed to take over when its session halted. A new halt SHALL consider all routes again.

#### Scenario: Only the failed fallback seems open
- **WHEN** the job fires, the halted provider is still closed and the only other route failed at the halt
- **THEN** the outcome is `hop` and no attempt is used

#### Scenario: Halted provider reopens
- **WHEN** the job fires after the halted provider has reopened
- **THEN** the session is resumed
