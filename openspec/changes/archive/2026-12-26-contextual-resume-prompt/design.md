# Design

## Context

`_launch_resume` passes a fixed string to `hermes chat -q`. The marker already stores `scheduled_at`, written moments after the halt, so it can serve as the interruption time without a new field.

## Goals / Non-Goals

**Goals:** give the model the facts it cannot know, and prevent repeated or invented work.

**Non-Goals:** settings, translations or describing the task itself.

## Decisions

**Wording.** One short paragraph:

> This session was interrupted by a usage limit at 2026-12-26 14:05 +0100 and resumed automatically at 2026-12-26 17:01 +0100. My last request still stands, even if a notice above says it was not processed or asks me to send it again. Your last step may be incomplete. Check the current state of files and running processes before continuing, and don't repeat finished work. If the task was already complete, say so and stop.

**"My last request still stands"** was added during implementation. Hermes closes a halted turn with "Your request was not processed. Send it again if you still want me to carry it out.", which could make the model wait for the user.

**Dates are included, not only times,** because a weekly or monthly wait spans days.

**A pure function builds the text** from the marker and the current time, so tests need no process. It is passed as one argument, as today, so no shell quoting is involved.

**The provider is not named.** The session may resume on another one, and the name does not change what the model should do.

## Risks / Trade-offs

- [A model answers "already complete" too readily] → The message asks for a state check first. Try it on a real interrupted task before archiving.
- [English message in a non-English session] → Same as today.
