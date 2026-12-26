# provider-failover Specification

## Purpose
After a halt, decide whether another configured provider can carry on in the current turn or whether the session has to wait, and until when. Hermes performs the switch itself; the plugin only decides whether a resume is needed.

## Requirements

### Requirement: Routes come from Hermes configuration
The plugin SHALL build its routes from Hermes's configuration: the primary `model` first, then `fallback_providers`, then the legacy `fallback_model`, in the user's order. It SHALL skip entries without a provider or model, and duplicates of the same provider and model. It SHALL have no route settings of its own.

#### Scenario: Primary with a fallback chain
- **WHEN** the primary is `anthropic` and the fallbacks are `openai-codex`, `glm` and `copilot`
- **THEN** the routes are those four, in that order

#### Scenario: Duplicate and malformed entries
- **WHEN** the chain repeats `zai/glm-4.6` with different letter case and contains an entry with no provider
- **THEN** one `zai/glm-4.6` route remains and the malformed entry is ignored

#### Scenario: Model given as a plain string
- **WHEN** `model` is a string with no provider
- **THEN** it contributes no route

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

### Requirement: Route usability
A route SHALL be closed while its provider has an unexpired halt record or, for a supported provider, a usage window that blocks its model. When both apply, the later time SHALL be its reopening time. A route with no known closure SHALL count as usable.

#### Scenario: Usage unknown
- **WHEN** a Copilot route has no halt record
- **THEN** it counts as usable

#### Scenario: Recently halted provider without usage data
- **WHEN** Copilot has a halt record expiring in 30 minutes
- **THEN** its route is closed for 30 minutes

### Requirement: Failover when a later route is usable
When a route after the halted provider's first route, on a different provider, is usable, the plugin SHALL schedule no resume and leave the switch to Hermes. If the halted provider is not among the routes, all routes SHALL be considered.

#### Scenario: Next route closed, following one open
- **WHEN** `anthropic` halts, `openai-codex` is closed and `zai` is usable
- **THEN** no resume is scheduled and Hermes continues on its fallback chain

#### Scenario: Another model on the halted provider
- **WHEN** `anthropic` halts and the only other open route is another `anthropic` model
- **THEN** that route is not treated as an alternative

### Requirement: Wait for the earliest reopening
When no later route is usable, the plugin SHALL plan one resume at the earliest reopening among the halted provider and all routes on other providers, including earlier ones, and never less than 120 seconds away.

#### Scenario: Every provider closed
- **WHEN** `anthropic` reopens in 5 hours, `openai-codex` in 2 hours and `zai` in 1 hour
- **THEN** the resume is planned in 1 hour

#### Scenario: Only the primary is open
- **WHEN** `zai` halts, no later route is usable and the primary is already open
- **THEN** the resume is planned 120 seconds from now

#### Scenario: No routes configured
- **WHEN** no routes can be read from the configuration
- **THEN** the resume is planned for the halted provider's reopening

### Requirement: Wait when the switch fails
When a turn fails after a halt that was left to Hermes's fallback chain, and no provider call has succeeded since that halt, the plugin SHALL plan a resume as if the fallbacks it had counted as usable were closed with no reopening time. The notification SHALL name the providers of these fallbacks. The plugin SHALL NOT do this for a turn that was interrupted by the user.

#### Scenario: Fallback not set up
- **WHEN** `anthropic` halts, the only fallback is not set up in Hermes and the turn fails
- **THEN** a resume is scheduled for the reopening of `anthropic`, and the notification names the fallback

#### Scenario: Fallback rejects the login
- **WHEN** `anthropic` halts, Hermes switches to a fallback that answers 401 and the turn fails
- **THEN** a resume is scheduled for the reopening of `anthropic`

#### Scenario: Another fallback answers
- **WHEN** the first fallback is not set up and the second one answers
- **THEN** no resume is scheduled

#### Scenario: Later failure after a successful switch
- **WHEN** a fallback has answered and the turn fails later for another reason
- **THEN** no resume is scheduled

#### Scenario: User stops the turn
- **WHEN** the user interrupts the turn after the halt
- **THEN** no resume is scheduled

#### Scenario: A later fallback halts as well
- **WHEN** Hermes passes over a fallback that is not set up and the next fallback reaches its usage limit
- **THEN** the resume is planned for the earliest reopening of the providers that hit a limit, not for the one that was passed over
