---
name: test-review
group: Code review
description: Check that tests really prove the behaviour
---
For each test ask which code change would make it fail. Flag tests that only check mocks, assert nothing meaningful, depend on order or time, or repeat the implementation.
List untested branches, error paths and boundary values, most important first.
