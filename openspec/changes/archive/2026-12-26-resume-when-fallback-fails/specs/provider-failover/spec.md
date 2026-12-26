# Spec Delta

## ADDED Requirements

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
