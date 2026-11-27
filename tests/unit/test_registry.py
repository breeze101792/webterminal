"""T-0020 … T-0024 — the process-wide session table."""

from __future__ import annotations

import logging
import threading
import time
import types

import pytest

from webterminal import registry as registry_module
from webterminal.registry import CapacityReached, Registry


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def monotonic(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr(
        registry_module, "time", types.SimpleNamespace(monotonic=fake.monotonic)
    )
    return fake


def test_exactly_max_reservations_succeed() -> None:
    """T-0020: N threads racing for ``max`` slots leave exactly ``max`` winners."""

    for maximum, threads in ((4, 16), (8, 24)):
        registry = Registry(maximum)
        barrier = threading.Barrier(threads)
        won: list[str] = []
        lost: list[str] = []
        lock = threading.Lock()

        def worker() -> None:
            barrier.wait()
            try:
                slot = registry.reserve()
            except CapacityReached:
                with lock:
                    lost.append("full")
            else:
                with lock:
                    won.append(slot.id)

        workers = [threading.Thread(target=worker) for _ in range(threads)]
        for worker_thread in workers:
            worker_thread.start()
        for worker_thread in workers:
            worker_thread.join(15)

        assert len(won) == maximum
        assert len(lost) == threads - maximum
        assert len(registry.snapshot()) == maximum


def test_release_twice_from_two_threads() -> None:
    """T-0021: a double release removes the slot once and never raises."""

    registry = Registry(2)
    slot = registry.reserve()
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def releaser() -> None:
        barrier.wait()
        try:
            registry.release(slot)
        except BaseException as exc:  # pragma: no cover - the test fails on it
            errors.append(exc)

    threads = [threading.Thread(target=releaser) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)

    assert errors == []
    assert registry.snapshot() == []
    assert registry.full() is False


def test_unattached_slot_is_swept_after_the_grace(clock, caplog) -> None:
    """T-0022: a reservation that never attaches is swept after 30 s."""

    registry = Registry(2)
    stale = registry.reserve()
    clock.advance(29.0)

    fresh = registry.reserve()
    assert {slot.id for slot in registry.snapshot()} == {stale.id, fresh.id}

    clock.advance(2.0)
    with caplog.at_level(logging.WARNING, logger="webterminal.registry"):
        third = registry.reserve()

    ids = {slot.id for slot in registry.snapshot()}
    assert stale.id not in ids
    assert fresh.id in ids and third.id in ids
    assert any(stale.id in record.getMessage() for record in caplog.records)


class BlockingSession:
    """Stands in for a session whose fork path is slow."""

    done = False

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def start(self) -> int:
        self.entered.set()
        self.release.wait(5.0)
        return 4242


def test_reserve_does_not_wait_for_a_blocked_start() -> None:
    """T-0023: the registry lock is not held across the fork path."""

    registry = Registry(4)
    first = registry.reserve()
    session = BlockingSession()
    blocked = threading.Thread(target=session.start)
    blocked.start()
    assert session.entered.wait(2.0)

    started = time.monotonic()
    second = registry.reserve()
    elapsed = time.monotonic() - started
    full = registry.full()

    session.release.set()
    blocked.join(5.0)

    assert elapsed < 0.5, f"reserve() waited {elapsed:.2f}s behind a blocked start()"
    assert len(registry.snapshot()) == 2
    assert full is False
    assert first.id != second.id


def test_full_follows_release() -> None:
    """T-0024: ``full()`` is True at the cap and False after a release."""

    registry = Registry(1)
    slot = registry.reserve()

    assert registry.full() is True

    registry.release(slot)
    assert registry.full() is False
