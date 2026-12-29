"""Bound JSON Schema validation for untrusted tool contracts and payloads."""
import atexit
from contextlib import suppress
import json
from pathlib import Path
import subprocess
import sys
import threading
from queue import Empty, LifoQueue
from functools import lru_cache
from time import monotonic

from jsonschema.exceptions import SchemaError

MAX_SCHEMA_BYTES = 128 * 1024
MAX_VALUE_BYTES = 4 * 1024 * 1024
MAX_DEPTH = 32
MAX_NODES = 4096
MAX_PATTERNS = 32
MAX_PATTERN_LENGTH = 256
TIMEOUT = 3.0
QUEUE_TIMEOUT = 10.0
STARTUP_TIMEOUT = 15.0


def _inspect(schema):
    stack = [(schema, 0)]
    nodes = patterns = 0
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if nodes > MAX_NODES or depth > MAX_DEPTH:
            raise SchemaError("Tool schema exceeds complexity limits")
        if not isinstance(item, (dict, list)):
            continue
        if nodes + len(stack) + len(item) > MAX_NODES:
            raise SchemaError("Too many schema nodes")
        if isinstance(item, dict):
            for key, value in item.items():
                if key in ("$ref", "$dynamicRef", "$recursiveRef"):
                    if not isinstance(value, str) or not value.startswith("#"):
                        raise SchemaError("Only local tool schema references are allowed")
                if key == "$schema" and value not in (
                    "http://json-schema.org/draft-07/schema",
                    "http://json-schema.org/draft-07/schema#",
                    "https://json-schema.org/draft-07/schema",
                    "https://json-schema.org/draft-07/schema#",
                    "https://json-schema.org/draft/2020-12/schema",
                    "https://json-schema.org/draft/2020-12/schema#",
                ):
                    raise SchemaError("Unsupported tool schema dialect")
                if key == "pattern" and isinstance(value, str):
                    patterns += 1
                    if len(value) > MAX_PATTERN_LENGTH:
                        raise SchemaError("Tool schema pattern too long")
                if key == "patternProperties" and isinstance(value, dict):
                    patterns += len(value)
                    if any(len(p) > MAX_PATTERN_LENGTH for p in value):
                        raise SchemaError("Tool schema pattern too long")
            if patterns > MAX_PATTERNS:
                raise SchemaError("Too many tool schema patterns")
            item = item.values()
        stack.extend((child, depth + 1) for child in item)


def _encode(value, limit):
    try:
        data = json.dumps(value, separators=(",", ":"), allow_nan=False).encode("ascii")
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise SchemaError("Invalid JSON for tool validation") from exc
    if len(data) > limit:
        raise SchemaError("Tool validation data too large")
    return data


class ValidatorUnavailable(RuntimeError):
    """No validation decision was made. Never treat this as a policy denial."""


class _Slot:
    process = None

    def stop(self):
        process, self.process = self.process, None
        if process is None:
            return
        process.kill()
        process.wait()
        try:
            with suppress(BrokenPipeError):
                process.stdin.close()
        finally:
            process.stdout.close()

    def exchange(self, payload, timeout):
        process = self.process
        if timeout <= 0:
            raise ValidatorUnavailable("Schema validation deadline expired")
        deadline = monotonic() + timeout
        timer = threading.Timer(timeout, process.kill)
        timer.start()
        try:
            if payload is not None:
                process.stdin.write(payload)
                process.stdin.flush()
            reply = process.stdout.readline(8).strip()
        finally:
            timer.cancel()
            timer.join()
        if not reply or monotonic() >= deadline:
            raise ValidatorUnavailable("Schema validator did not respond in time")
        return reply

    def run(self, payload):
        try:
            if self.process is None or self.process.poll() is not None:
                self.stop()
                self.process = subprocess.Popen(
                    [sys.executable, "-I", "-u", str(Path(__file__).with_name("_schema_worker.py"))],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                # Wait for jsonschema imports before starting the per-request clock.
                if self.exchange(None, STARTUP_TIMEOUT) != b"ready":
                    raise ValidatorUnavailable("Schema validator startup failed")
            result = self.exchange(payload, TIMEOUT)
            if result not in (b"0", b"1"):
                raise ValidatorUnavailable("Invalid schema validator response")
            return result == b"1"
        except ValidatorUnavailable:
            self.stop()
            raise
        except (OSError, ValueError, RuntimeError) as exc:
            self.stop()
            raise ValidatorUnavailable("Schema validator unavailable") from exc


# Reuse warm interpreters first. Only start extra processes for simultaneous work.
_pool = LifoQueue(maxsize=4)
for _ in range(_pool.maxsize):
    _slot = _Slot()
    _pool.put(_slot)
    atexit.register(_slot.stop)


def _run(schema, options):
    try:
        slot = _pool.get(timeout=QUEUE_TIMEOUT)
    except Empty as exc:
        raise ValidatorUnavailable("Schema validator pool is busy") from exc
    try:
        return slot.run(b"[" + schema + b"," + options + b"]\n")
    finally:
        _pool.task_done()
        _pool.put_nowait(slot)


@lru_cache(maxsize=128)
def _check(encoded):
    if not _run(encoded, b"null"):
        raise SchemaError("Invalid tool schema")


def check_schema(schema):
    _inspect(schema)
    _check(_encode(schema, MAX_SCHEMA_BYTES))


def matches(schema, value, *, formats=False, field=None):
    try:
        _inspect(schema)
        return _run(_encode(schema, MAX_SCHEMA_BYTES),
                    _encode([value, formats, field], MAX_VALUE_BYTES))
    except SchemaError:
        return False
