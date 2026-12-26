# usage-limit-detection Specification

## Purpose
Decide whether a failed provider call is a subscription usage-limit halt rather than an ordinary error or short throttle, work out when the provider reopens, and make Hermes stop retrying the closed window.

## Requirements

### Requirement: Supported providers
The plugin SHALL act only on failures from Anthropic, OpenAI Codex, Z.AI and GitHub Copilot. It SHALL match provider names case-insensitively, ignoring surrounding whitespace, and SHALL treat these aliases as the same provider: `codex` for `openai-codex`; `glm`, `z-ai`, `z.ai` and `zhipu` for `zai`; `github-copilot`, `github` and `github-models` for `copilot`.

#### Scenario: Alias of a supported provider
- **WHEN** a call to provider `glm` fails with a usage-limit error
- **THEN** the failure is handled as a `zai` halt

#### Scenario: Unsupported provider
- **WHEN** a call to `openrouter` fails with HTTP 429 and the text "usage limit"
- **THEN** the plugin declines and Hermes classifies the error normally

### Requirement: Halt candidates
The plugin SHALL consider a failure only when its status is HTTP 429 or its error text matches the provider's usage-limit signature. All other failures SHALL be declined.

#### Scenario: Unrelated server error
- **WHEN** a supported provider fails with HTTP 500 and text that matches no signature
- **THEN** the plugin declines

#### Scenario: Usage-limit text without a 429
- **WHEN** Copilot fails with HTTP 402 and `quota_exceeded`
- **THEN** the failure is a halt

### Requirement: Halt confirmed by usage windows
For Anthropic, OpenAI Codex and Z.AI, the plugin SHALL treat a candidate as a halt when an applicable usage window blocks the session, and SHALL use that window's reset time as the reopening time.

#### Scenario: Exhausted window behind a generic 429
- **WHEN** Codex returns 429 "rate limited" and its Session window is 100% used and resets in 3 hours
- **THEN** the failure is a halt that reopens in 3 hours, with source `usage_api`

#### Scenario: Short throttle
- **WHEN** Anthropic returns a per-minute 429, no window is exhausted and the text matches no signature
- **THEN** the plugin declines and Hermes's normal retry applies

### Requirement: Halt confirmed by error text
When no window is found to be blocking but the error text matches the signature, the plugin SHALL still treat the failure as a halt. It SHALL take the reopening time from the message when Hermes can parse one (source `error_text`), and otherwise SHALL use 30 minutes from now (source `fallback`).

#### Scenario: Reset time named in the message
- **WHEN** no blocking window is found and Hermes parses a reset delay from the matching error text
- **THEN** the halt reopens after that delay

#### Scenario: No reset time available
- **WHEN** Z.AI returns code `1308`, no windows are available and no reset delay can be parsed
- **THEN** the halt reopens 30 minutes from now

#### Scenario: Usage lookup fails
- **WHEN** the usage lookup raises an error and the text matches the signature
- **THEN** the failure is still a halt, based on the error text

### Requirement: Minimum reopening delay
For providers with usage windows, the plugin SHALL never report a reopening time less than 120 seconds away.

#### Scenario: Window about to reset
- **WHEN** the blocking window resets in 5 seconds
- **THEN** the halt reopens 120 seconds from now

### Requirement: Fail-fast verdict
On a halt, the plugin SHALL return a classification with reason `billing`, not retryable, that allows both credential rotation and provider fallback. Its message SHALL name the provider and the approximate local reopening time.

#### Scenario: Halt accepted
- **WHEN** a failure is classified as a halt
- **THEN** Hermes stops retrying the closed window and can move to its fallback chain in the same turn

### Requirement: Detection fails open
An error inside the plugin's classification hook SHALL be logged and SHALL NOT reach Hermes.

#### Scenario: Unexpected error during classification
- **WHEN** classification raises an exception
- **THEN** the plugin declines and Hermes classifies the error normally
