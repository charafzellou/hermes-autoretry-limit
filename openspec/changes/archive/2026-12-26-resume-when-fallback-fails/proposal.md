# Proposal

## Why

When a provider hits its limit and a fallback seems to have usage left, the plugin schedules nothing and leaves the switch to Hermes. If that fallback does not work, for example because it is not set up or its login was revoked, the turn fails and the session stays stopped with no resume and no notification.

## What Changes

- If the turn ends as failed after a usage limit and no fallback answered, the plugin schedules a resume after all.
- Fallbacks that failed this way are ignored for that wait, so the resume does not fail on them again.
- The notification and `hermes autoretry status` name the fallbacks that did not work.
- A turn that the user stopped is left alone, as before.
- The version becomes 0.5.0.

Out of scope: checking fallbacks in advance, and repairing them.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `provider-failover`: what happens when the switch to a fallback does not work.
- `scheduled-resume`: failed fallbacks do not count as open.
- `resume-management`: the status names them.

The notification text is documented here rather than in `resume-notifications`, which is not archived yet.

## Impact

- Code: `__init__.py`, `failover.py`, `cli.py` and their tests, with one more Hermes hook, `on_session_end`, also listed in `plugin.yaml`.
- Tests: `tests/e2e_failover.py` and its fake provider.
- Docs: `README.md` and the pages in `docs/`.
