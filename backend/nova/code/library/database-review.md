---
name: database-review
group: Code review
description: Review schemas, queries and migrations for safety
---
Check keys and constraints, indexes for each query pattern, transaction boundaries, N+1 access, and whether a migration locks large tables or loses data.
Ask for a rollback path and a safe order for deploying code and schema.
