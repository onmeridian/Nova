from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from jsonschema.exceptions import SchemaError

from nova.tools import schema_guard as guard
from nova.tools.mcp.health import McpServerValidationFailed, _tool_contract


@pytest.mark.parametrize("keyword", ["$ref", "$dynamicRef", "$recursiveRef"])
@pytest.mark.parametrize("reference", ["https://example.invalid/schema", "other.json", "file:///example"])
def test_nonlocal_references_never_reach_worker(monkeypatch, keyword, reference):
    monkeypatch.setattr(guard, "_run", lambda *_: pytest.fail("unexpected resolution"))
    schema = {"properties": {"item": {"allOf": [{keyword: reference}]}}}
    with pytest.raises(SchemaError):
        guard.check_schema(schema)
    assert not guard.matches(schema, {})


@pytest.mark.parametrize("side", ["input_schema", "output_schema"])
def test_health_rejects_unsafe_contract(side):
    with pytest.raises(McpServerValidationFailed) as rejected:
        _tool_contract(SimpleNamespace(**{side: {"$ref": "remote.json"}}))
    assert rejected.value.code == "invalid_tool_schema"


def test_local_reference_and_default_keep_root_context():
    schema = {"$defs": {"count": {"type": "integer"}},
              "properties": {"limit": {"$ref": "#/$defs/count"}}}
    guard.check_schema(schema)
    assert guard.matches(schema, {"limit": 1})
    assert guard.matches(schema, 1, field="limit")
    assert not guard.matches(schema, "1", field="limit")
    assert not guard.matches({"$ref": "#/missing"}, 1)
    assert not guard.matches({"format": "email"}, "bad", formats=True)


def test_complexity_limits():
    deep = {}
    for _ in range(guard.MAX_DEPTH + 1):
        deep = {"items": deep}
    for schema in (deep, {"enum": list(range(guard.MAX_NODES))},
                   {"pattern": "a" * (guard.MAX_PATTERN_LENGTH + 1)},
                   {"description": "a" * guard.MAX_SCHEMA_BYTES},
                   {"patternProperties": {str(i): {} for i in range(guard.MAX_PATTERNS + 1)}}):
        with pytest.raises(SchemaError):
            guard.check_schema(schema)


def test_expired_worker_is_discarded_and_next_request_recovers(monkeypatch):
    slot = guard._Slot()
    try:
        assert slot.run(b"[{},null]\n")
        old = slot.process
        with monkeypatch.context() as patch, pytest.raises(guard.ValidatorUnavailable):
            patch.setattr(guard, "TIMEOUT", 0)
            slot.run(b"[{},null]\n")
        assert old.poll() is not None
        assert slot.run(b"[{},null]\n")
    finally:
        slot.stop()


def test_worker_pipe_break_during_flush_and_close():
    slot = guard._Slot()
    worker = slot.process = Mock()
    worker.poll.return_value = None
    worker.stdin.flush.side_effect = BrokenPipeError()
    worker.stdin.close.side_effect = BrokenPipeError()
    with pytest.raises(guard.ValidatorUnavailable):
        slot.run(b"[{},null]\n")
    assert slot.process is None
    worker.wait.assert_called_once()
    worker.stdin.close.assert_called_once()
    worker.stdout.close.assert_called_once()


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_draft7_uses_its_own_tuple_rules_and_stays_offline(scheme):
    schema = {"$schema": f"{scheme}://json-schema.org/draft-07/schema#",
              "type": "array", "items": [{"type": "integer"}], "additionalItems": False}
    guard.check_schema(schema)
    assert guard.matches(schema, [1])
    assert not guard.matches(schema, [1, 2])
    schema["items"] = [{"$ref": "https://example.invalid/data"}]
    with pytest.raises(SchemaError):
        guard.check_schema(schema)


def test_pool_exhaustion_is_not_a_policy_denial(monkeypatch):
    monkeypatch.setattr(guard, "_pool", guard.LifoQueue(1))
    monkeypatch.setattr(guard, "QUEUE_TIMEOUT", 0)
    with pytest.raises(guard.ValidatorUnavailable):
        guard.matches({}, {})


def test_parallel_requests_have_independent_workers(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    barrier = Barrier(2, timeout=5)
    run = guard._Slot.run

    def together(slot, payload):
        barrier.wait()
        return run(slot, payload)

    monkeypatch.setattr(guard._Slot, "run", together)
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert all(executor.map(lambda n: guard.matches({"type": "integer"}, n), range(4)))
