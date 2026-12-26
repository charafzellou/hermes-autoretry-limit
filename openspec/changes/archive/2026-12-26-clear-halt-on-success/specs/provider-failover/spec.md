# Spec Delta

## MODIFIED Requirements

### Requirement: Halt record per provider
Every halt SHALL be recorded for the whole provider and kept across processes until its reopening time passes or a later call to that provider succeeds. If a provider halts more than once, the latest reopening time SHALL be kept.

#### Scenario: Earlier reopening reported later
- **WHEN** a provider recorded as closed for 100 seconds halts again with a reopening in 50 seconds
- **THEN** the 100-second record is kept

#### Scenario: Record file missing or corrupt
- **WHEN** the record cannot be read
- **THEN** no provider is considered recorded as closed

#### Scenario: Provider recovers early
- **WHEN** a call to `anthropic` that began after its halt was recorded succeeds, in any session
- **THEN** the `anthropic` record is removed and records of other providers are kept

#### Scenario: Retry on another credential
- **WHEN** the request that hit the halt is retried by Hermes on another credential and succeeds
- **THEN** the record is removed, although the request began before the halt

#### Scenario: Older call finishes after the halt
- **WHEN** a different call that began before the halt was recorded succeeds afterwards
- **THEN** the record is kept

#### Scenario: Success on a fallback provider
- **WHEN** `anthropic` is halted and a call to `openai-codex` succeeds
- **THEN** the `anthropic` record is kept

#### Scenario: Record written by an earlier version
- **WHEN** a record has no recording time
- **THEN** it still closes the provider, and any later successful call to that provider removes it
