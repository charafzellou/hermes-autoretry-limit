# Tasks

- [x] 1.1 Build the message from the marker and current time in `__init__.py` and pass it to `_launch_resume`; verify with tests for both times, a missing or unreadable `scheduled_at`, and the exact launch arguments
- [x] 1.2 Update the quoted message in `docs/how-it-works.md` and `docs/faq-and-troubleshooting.md`; verify that a search for "Continue where we left off" finds no stale text
- [x] 1.3 Resume one interrupted session in a throwaway `HERMES_HOME` and confirm that the stored user message has the expected text; run the full test suite and `openspec validate --all --strict`
