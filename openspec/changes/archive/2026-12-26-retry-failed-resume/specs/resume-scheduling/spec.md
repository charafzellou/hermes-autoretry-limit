# Spec Delta

## MODIFIED Requirements

### Requirement: Progress cancels the resume
After any successful provider call in a session, the plugin SHALL delete that session's marker so that a queued job does nothing when it fires, unless the call was made by the resume attempt that the marker's own job started. The cron job itself SHALL be left in place.

#### Scenario: Session continues before the reset
- **WHEN** a call succeeds in a session with a pending resume
- **THEN** the marker is deleted and the queued job later ends as `obsolete`

#### Scenario: Call made by the resume attempt
- **WHEN** a call succeeds in the turn that the session's own job started, even if Hermes runs it in an already running backend
- **THEN** the marker is kept until that attempt ends

#### Scenario: User continues the session during an attempt
- **WHEN** a call succeeds in another turn of the same session while an attempt is running
- **THEN** the marker is deleted and the attempt is not repeated
