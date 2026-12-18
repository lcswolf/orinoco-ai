"""Shared local model generation coordination and bounded request capacity."""

import asyncio
from threading import Lock
from orinoco.runtime_settings import get_runtime_setting

# One generation runs at a time. A fixed number of additional chat requests may
# wait; excess requests are rejected instead of accumulating indefinitely.
MAX_PENDING_GENERATIONS = int(get_runtime_setting("limits.max_pending_generations"))
if not 0 <= MAX_PENDING_GENERATIONS <= 32:
    raise RuntimeError("ORINOCO_MAX_PENDING_GENERATIONS must be between 0 and 32.")

generation_lock = asyncio.Semaphore(1)
generation_capacity = asyncio.BoundedSemaphore(MAX_PENDING_GENERATIONS + 1)


# Track admitted chat requests without inspecting asyncio semaphore internals.
_generation_slots_in_use = 0
_generation_slots_guard = Lock()


def register_generation_slot() -> None:
    """Record one request after it has acquired bounded generation capacity."""
    global _generation_slots_in_use
    with _generation_slots_guard:
        _generation_slots_in_use += 1


def release_generation_slot() -> None:
    """Release one previously registered generation slot."""
    global _generation_slots_in_use
    with _generation_slots_guard:
        _generation_slots_in_use = max(0, _generation_slots_in_use - 1)


def get_generation_queue_depth() -> int:
    """Return admitted requests waiting behind the active generation, if any."""
    with _generation_slots_guard:
        return max(0, _generation_slots_in_use - 1)
