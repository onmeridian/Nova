"""Tests for per-user cancellation isolation and shared trace_id handles."""

from nova.orchestration.cancellation import RunCancellationRegistry


def test_cancel_is_scoped_to_owner():
    h1 = RunCancellationRegistry.register("shared-trace", user_id="user_a")
    try:
        assert RunCancellationRegistry.cancel("shared-trace", user_id="user_b") is False
        assert not h1.is_cancelled()

        assert RunCancellationRegistry.cancel("shared-trace", user_id="user_a") is True
        assert h1.is_cancelled()
    finally:
        RunCancellationRegistry.unregister(h1)


def test_shared_trace_id_handles_do_not_clobber_each_other():
    h1 = RunCancellationRegistry.register("dup-trace", user_id="user_a")
    h2 = RunCancellationRegistry.register("dup-trace", user_id="user_a")
    try:
        RunCancellationRegistry.unregister(h1)
        assert RunCancellationRegistry.cancel("dup-trace", user_id="user_a") is True
        assert not h1.is_cancelled()
        assert h2.is_cancelled()
    finally:
        RunCancellationRegistry.unregister(h2)
