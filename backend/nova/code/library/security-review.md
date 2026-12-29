---
name: security-review
group: Code review
description: Check code for injection, broken access control and leaked secrets
---
Trace every outside input (requests, files, environment, third-party replies) to where it is used.
Check: access control on each route and record, injection (SQL, shell, HTML, path), server-side requests to user-supplied URLs, secrets in code or logs, unsafe deserialization, weak session handling, missing size and rate limits.
Report each issue with how it could be exploited and the fix. Say which areas you did not review.
