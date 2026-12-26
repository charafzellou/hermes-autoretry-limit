# monthly-allowance-bench Specification

## Purpose
Keep Hermes from sending requests to a monthly-allowance provider (GitHub Copilot) once its allowance is spent, until the allowance resets.

## Requirements

### Requirement: Spent allowance lasts until next month
When Copilot's error text shows its allowance is spent, the plugin SHALL treat it as a halt that reopens on the 1st of the next month at 00:00 UTC, without querying a usage API.

#### Scenario: Quota exceeded in December
- **WHEN** Copilot returns `quota_exceeded` on 31 December 2026 at 23:59 UTC
- **THEN** it reopens on 1 January 2027 at 00:00 UTC

#### Scenario: Copilot throttle
- **WHEN** Copilot returns 429 with no quota text
- **THEN** the plugin declines and Copilot is not benched

### Requirement: Fallback walk skips a benched provider
While Copilot is benched, the plugin SHALL make Hermes's fallback walk skip it, under any of its aliases, without sending a request. For all other providers, and once the bench expires, Hermes's own skip decision SHALL apply unchanged.

#### Scenario: Benched Copilot in the chain
- **WHEN** Hermes's fallback walk reaches `github-copilot` while Copilot is benched
- **THEN** it is skipped and the skip is logged

#### Scenario: Bench expired
- **WHEN** the recorded reopening time has passed
- **THEN** Hermes decides whether to try Copilot

#### Scenario: Other halted provider
- **WHEN** the walk reaches `openai-codex` while it has a halt record
- **THEN** Hermes decides whether to try it

### Requirement: Bench can be lifted by hand
Removing the `copilot` entry from `state/provider_halts.json` SHALL lift the bench without a restart.

#### Scenario: User bought more requests
- **WHEN** the user deletes the `copilot` entry
- **THEN** the next fallback walk no longer skips Copilot because of the bench

### Requirement: Skip integration fails open
The skip SHALL be installed at most once per process. If Hermes's skip function is unavailable, the plugin SHALL keep working without it, and SHALL log one warning per process when Hermes is present but the function no longer exists.

#### Scenario: Hermes renamed the function
- **WHEN** Hermes no longer provides the function the plugin wraps
- **THEN** a single warning is logged and Copilot may be tried on each walk

#### Scenario: Error in the skip check
- **WHEN** the bench check raises an error
- **THEN** Hermes's own skip decision applies

### Requirement: Success lifts the bench
A successful Copilot call that is newer than the bench SHALL lift the bench, under any of Copilot's aliases.

#### Scenario: Allowance raised during the month
- **WHEN** Copilot is benched, is used as the primary provider and answers successfully
- **THEN** the bench is lifted and later fallback walks may try Copilot

#### Scenario: Only some models still answer
- **WHEN** the bench was lifted by one model and another model then returns `quota_exceeded`
- **THEN** Copilot is benched again after that one failed call
