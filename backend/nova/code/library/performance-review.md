---
name: performance-review
group: Code review
description: Find slow queries, repeated work and memory growth
---
Find the hot paths first. Look for queries inside loops, missing indexes, loading whole tables or files, repeated computation, blocking calls in async code, unbounded caches and lists, and large payloads.
Estimate the cost with realistic sizes. Propose a fix only where the gain is worth the added complexity, and say how to measure it.
