---
name: concurrency-review
group: Code review
description: Find races, deadlocks and unsafe shared state
---
List the shared state and who writes it. Check read-then-write gaps, missing awaits, cancellation and cleanup, lock order and duplicate delivery.
Describe the exact interleaving that breaks, then the fix.
