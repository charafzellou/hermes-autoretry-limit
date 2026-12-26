# usage-window-lookup Specification

## Purpose
Read each subscription's usage windows from the provider and identify which exhausted window actually blocks the session, without exposing credentials or failing the caller.

## Requirements

### Requirement: Window sources
The plugin SHALL read Anthropic and OpenAI Codex windows through Hermes's account-usage helper, and Z.AI windows from Z.AI's quota endpoint using the key Hermes resolves for `zai`.

#### Scenario: Z.AI key missing
- **WHEN** Hermes resolves no Z.AI key
- **THEN** no request is sent and no windows are reported

#### Scenario: Z.AI rejects the bearer form
- **WHEN** the quota endpoint answers 401 or 403 to `Bearer <key>`
- **THEN** the plugin retries once with the raw key as the authorization value

### Requirement: Z.AI quota parsing
The plugin SHALL read the 5-hour and weekly windows from `TOKENS_LIMIT` and `CREDIT_LIMIT` rows, and SHALL ignore every other row type and window size. Malformed payloads SHALL yield no windows.

#### Scenario: Monthly tool budget present
- **WHEN** the payload contains a `TIME_LIMIT` row alongside token rows
- **THEN** only the token windows are reported

#### Scenario: Malformed payload
- **WHEN** the payload is empty or its limits are not a list
- **THEN** no windows are reported

### Requirement: Z.AI key stays on official hosts
The plugin SHALL send the Z.AI key only to `https://open.bigmodel.cn` when the configured host ends with `bigmodel.cn`, and to `https://api.z.ai` in every other case. It SHALL NOT follow redirects.

#### Scenario: Custom base URL
- **WHEN** the configured Z.AI base URL is `https://evil.example.com/v4`
- **THEN** the quota request goes to `https://api.z.ai`

### Requirement: Blocking window selection
A window SHALL block the session when it is at least 99% used, has a reset time in the future and applies to the model. When several windows block, the latest reset SHALL win.

#### Scenario: Weekly and 5-hour windows both exhausted
- **WHEN** the 5-hour window resets in 2 hours and the weekly window in 90 hours, both at 100%
- **THEN** the blocking reset is in 90 hours

#### Scenario: Reset already past
- **WHEN** an exhausted window's reset time has passed
- **THEN** that window does not block

### Requirement: Model-family windows
A window labelled for the Opus or Sonnet family SHALL apply only to models of that family.

#### Scenario: Opus week exhausted on a Sonnet session
- **WHEN** "Opus week" is exhausted and the session uses a Sonnet model
- **THEN** "Opus week" does not block the session

### Requirement: Cached, non-raising lookup
Lookup results, including failures, SHALL be reused for 60 seconds per provider within a process. A failed lookup SHALL be logged and SHALL yield no windows.

#### Scenario: Repeated lookup
- **WHEN** the same provider is looked up twice within 60 seconds
- **THEN** the provider's usage API is called once

#### Scenario: Network failure
- **WHEN** the usage API cannot be reached
- **THEN** a warning is logged and no windows are reported
