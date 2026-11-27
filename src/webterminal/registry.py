"""The process-wide session table: reserve, attach, release, sweep."""

from __future__ import annotations

import logging
import secrets
import threading
import time
from dataclasses import dataclass, replace

logger = logging.getLogger(__name__)

RESERVE_GRACE_S = 30.0
SWEEP_INTERVAL_S = 10.0
SLOT_ID_BYTES = 16


class CapacityReached(Exception):
    """No session slot is available."""


@dataclass
class Slot:
    """One reserved capacity unit; ``session`` is None until the view attaches."""

    id: str
    created: float
    session: object | None = None


class Registry:
    """One dict and one lock for the process lifetime."""

    def __init__(self, max_sessions: int) -> None:
        self._max = max_sessions
        self._slots: dict[str, Slot] = {}
        self._lock = threading.Lock()
        self._last_sweep = 0.0

    def reserve(self) -> Slot:
        """Atomically check capacity and claim a slot, sweeping first if needed."""

        with self._lock:
            now = time.monotonic()
            if len(self._slots) >= self._max or now - self._last_sweep >= SWEEP_INTERVAL_S:
                self._sweep_locked(now)
            if len(self._slots) >= self._max:
                raise CapacityReached()
            slot = Slot(id=secrets.token_urlsafe(SLOT_ID_BYTES), created=now)
            self._slots[slot.id] = slot
            return slot

    def attach(self, slot: Slot, session: object) -> None:
        """Record the session for a reserved slot; a second call is a no-op."""

        with self._lock:
            current = self._slots.get(slot.id)
            if current is None:
                logger.warning("ERR-REG-0001: attach to unknown slot %s", slot.id)
                return
            if current.session is None:
                current.session = session

    def release(self, slot: Slot) -> None:
        """Remove a slot by id; safe to call twice and from two threads."""

        with self._lock:
            if self._slots.pop(slot.id, None) is None:
                logger.warning("ERR-REG-0001: release of unknown slot %s", slot.id)

    def full(self) -> bool:
        """Advisory capacity report; ``reserve`` remains authoritative."""

        with self._lock:
            return len(self._slots) >= self._max

    def snapshot(self) -> list[Slot]:
        """Return a copy of the slot list, never the live dict."""

        with self._lock:
            return [replace(slot) for slot in self._slots.values()]

    def sweep(self, now: float, reserve_grace_s: float) -> list[str]:
        """Remove leaked or finished slots; return the removed ids."""

        with self._lock:
            return self._sweep_locked(now, reserve_grace_s)

    def _sweep_locked(self, now: float, reserve_grace_s: float = RESERVE_GRACE_S) -> list[str]:
        self._last_sweep = now
        removed: list[str] = []
        for slot_id, slot in list(self._slots.items()):
            if slot.session is None:
                if now - slot.created > reserve_grace_s:
                    del self._slots[slot_id]
                    removed.append(slot_id)
                    logger.warning("swept unattached slot %s after %.0fs", slot_id, now - slot.created)
                continue
            if getattr(slot.session, "done", False):
                del self._slots[slot_id]
                removed.append(slot_id)
                logger.warning("swept finished slot %s", slot_id)
        return removed
