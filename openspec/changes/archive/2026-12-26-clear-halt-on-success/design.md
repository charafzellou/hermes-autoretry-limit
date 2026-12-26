# Design

## Context

`provider_halts.json` maps each provider to the time it reopens. Entries end only when that time passes. Hermes's `post_api_request` hook reports `provider` and `started_at` for each successful call, and the plugin already uses it to cancel resumes.

## Goals / Non-Goals

**Goals:** trust a real success over a prediction, without letting an older overlapping call erase a fresh halt.

**Non-Goals:** per-credential or per-model records. Model-specific windows for Anthropic are still checked through the usage API.

## Decisions

**Store when the halt was recorded.** Entries become `{"reopens": <epoch>, "recorded": <epoch>, "request": <id>}`, and plain numbers are still read. If a second halt arrives, `recorded` moves forward even when the older, later `reopens` is kept.
- *Clearing on any success* was rejected: sessions run in parallel, so a call already in flight could erase a new halt.

**Compare the request ID as well.** Found during implementation: Hermes sets `started_at` once per request, not per attempt. When it retries on another credential, the success still reports the original start time, so the time check alone would ignore the main case this change is for. Both hooks report the same `api_request_id`, and attempts within a request run one after another, so a success with the halted request's ID is always newer than the halt.

**A missing `started_at` keeps the record** when the entry has a recording time. The record expires by itself, so keeping it is the safer mistake.

**Write only when something is removed.** The hook runs after every successful call, so the usual case stays a single small read.

**Copilot is included.** If some models still answer while others are out of quota, the bench may be lifted wrongly. The cost is one fast failed call, which benches it again.

## Risks / Trade-offs

- [Two processes update the file at once and one entry is lost] → This can already happen. A lost entry costs one failed call. Not addressed here.
- [Rolling back] → The previous version ignores the new entry format, so those providers count as open until they next halt.
