# job-cleanup Specification

## Purpose
Remove the plugin's own retired cron jobs, their output and their scripts after a week, without touching anything else.

## Requirements

### Requirement: Remove old retired jobs
The plugin SHALL record when each of its jobs retires. At least 7 days later, it SHALL remove the job from Hermes together with its saved output, and then delete the job's script.

#### Scenario: Job retired 8 days ago
- **WHEN** cleanup runs and a job retired 8 days ago
- **THEN** the job, its output and its script are removed

#### Scenario: Job retired yesterday
- **WHEN** cleanup runs and a job retired yesterday
- **THEN** the job, its output and its script are kept

#### Scenario: Job already removed by the user
- **WHEN** a recorded job no longer exists in Hermes
- **THEN** its script is deleted and it is dropped from the record

### Requirement: Only its own finished jobs
Cleanup SHALL remove only jobs recorded as retired and scripts belonging to them. A job named in a session's marker SHALL never be removed.

#### Scenario: Other cron jobs
- **WHEN** the user has cron jobs and scripts of their own
- **THEN** cleanup does not change them

#### Scenario: Session still waiting
- **WHEN** a marker names a job that is recorded as retired
- **THEN** the job is kept

#### Scenario: Leftovers from an earlier version
- **WHEN** a retired job is not in the record
- **THEN** it is kept

### Requirement: Cleanup stays in the background
Cleanup SHALL run at the end of a run that retires its job or in which a resume attempt failed, after the session's work has ended, and SHALL remove at most 10 jobs each time. A failure SHALL be logged, SHALL NOT change the outcome of the run and SHALL be tried again the next time.

#### Scenario: Removal fails
- **WHEN** Hermes cannot remove a job
- **THEN** its script and record are kept and the next cleanup tries again

#### Scenario: Many leftovers
- **WHEN** 25 jobs are due for removal
- **THEN** 10 are removed now and the rest during later cleanups
