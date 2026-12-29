---
name: error-handling-review
group: Code review
description: Find swallowed errors and unclear failure behaviour
---
Look for empty catches, lost causes, retries without limits or backoff, missing timeouts, partial writes and messages that leak internals.
For each failure say what the user sees and what gets logged.
