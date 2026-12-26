# resume-notifications Specification

## Purpose
Tell the user when a session waits, has been resumed or will not be resumed, without setup and without revealing the conversation.

## Requirements

### Requirement: Announced events
The plugin SHALL send one notification when a session starts waiting, when an automatic resume has finished successfully, and when a session will not be resumed automatically. It SHALL NOT send one for hourly checks, for an attempt that will be repeated or for a switch to a fallback provider.

#### Scenario: Session starts waiting
- **WHEN** a resume is scheduled
- **THEN** the notification names the provider and the expected resume time

#### Scenario: Scheduler not running
- **WHEN** a resume is scheduled while no scheduler is running
- **THEN** the notification also says that the gateway must be started

#### Scenario: Job could not be created
- **WHEN** a session is stored for a later scheduling try
- **THEN** the notification says that scheduling failed and will be tried again

#### Scenario: Scheduling works after all
- **WHEN** the job of such a session is created later
- **THEN** a second notification names the expected resume time

#### Scenario: Resume finished
- **WHEN** a resume attempt succeeds
- **THEN** the notification says that the session was resumed

#### Scenario: Session will not be resumed
- **WHEN** a session has used its last attempt, has expired or would exceed the maximum wait
- **THEN** the notification gives the reason and the manual resume command

#### Scenario: Provider still closed
- **WHEN** an hourly check finds every provider closed
- **THEN** no notification is sent

### Requirement: Notification target
The plugin setting `notify` SHALL choose the target: `desktop`, which is the default, `off`, or any target that `hermes send --to` accepts. A value that is not a target SHALL count as the default.

#### Scenario: Setting not changed
- **WHEN** `notify` is not set
- **THEN** a desktop notification is shown

#### Scenario: Messaging platform
- **WHEN** `notify` is `telegram`
- **THEN** the message is sent to Hermes's Telegram home channel and no desktop notification is shown

#### Scenario: Turned off
- **WHEN** `notify` is `off`, which YAML may store as `false`
- **THEN** nothing is sent

### Requirement: No conversation content
A notification SHALL contain only the event, the provider, times, the session ID and the resume command.

#### Scenario: Sensitive session
- **WHEN** a session contains private text
- **THEN** none of it appears in the notification

### Requirement: Notifications never interfere
Sending SHALL take at most 10 seconds and SHALL NOT delay a Hermes turn. A failure SHALL be logged and SHALL NOT change what happens to the session.

#### Scenario: Notification tool missing
- **WHEN** a Linux system has no `notify-send`
- **THEN** the failure is logged and the resume is scheduled as usual
