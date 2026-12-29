---
name: code-review
group: Code review
description: Review changes for bugs, risks and missing tests
---
Read the whole diff before commenting, then the code around each change.
Look for, in this order: wrong results, unhandled errors and empty or boundary input, security holes, data loss, broken callers, races, missing tests.
For each finding give the file and line, what goes wrong and with which input, and the smallest fix.
Rank by severity. Separate must-fix from suggestions. Say what you did not check. Don't report style a linter handles.
