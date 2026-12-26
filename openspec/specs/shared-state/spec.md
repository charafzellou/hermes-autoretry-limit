# shared-state Specification

## Purpose
Keep the plugin's state files complete and consistent when several Hermes sessions and resume jobs use them at the same time.

## Requirements

### Requirement: Complete files only
The plugin SHALL replace a state file in one step, so that a reader sees the previous or the new content and never a partial file.

#### Scenario: Read during a write
- **WHEN** one process reads the halt records while another writes them
- **THEN** the reader gets a complete version

#### Scenario: File briefly in use on Windows
- **WHEN** Windows refuses to read or replace a file because another process is using it
- **THEN** the access is tried again for up to half a second before it counts as failed

#### Scenario: Process killed while writing
- **WHEN** a process is killed before its write has finished
- **THEN** the previous file is still intact

### Requirement: No lost updates
Updates to state files from different processes SHALL be applied one after another.

#### Scenario: Two providers halt together
- **WHEN** two sessions record halts of different providers at the same time
- **THEN** both records are kept

### Requirement: Deleted markers stay deleted
A resume job SHALL change or delete a marker only if the marker still exists and still names that job. If a job finds the marker gone or taken over before it starts a resume, it SHALL NOT start one.

#### Scenario: User continues during an update
- **WHEN** the user's successful call deletes a marker while a resume job is about to update it
- **THEN** the marker stays deleted

#### Scenario: User continues just before a launch
- **WHEN** the user's successful call deletes the marker while the job is checking for an open provider
- **THEN** no session is started and the outcome is `obsolete`

#### Scenario: Newer job takes over during an update
- **WHEN** a newer job takes over the marker while the older job is about to update it
- **THEN** the newer job's marker is unchanged

### Requirement: Locking never blocks Hermes
Waiting for another process SHALL take at most 2 seconds. After that, the update SHALL proceed without the lock and a warning SHALL be logged. A process that ends SHALL NOT leave the lock held.

#### Scenario: Lock held too long
- **WHEN** another process holds the lock for longer than 2 seconds
- **THEN** the update is still written and a warning is logged

#### Scenario: Lock holder crashes
- **WHEN** the process holding the lock is killed
- **THEN** the next update gets the lock normally
