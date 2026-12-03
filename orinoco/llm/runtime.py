"""Shared local model generation coordination and bounded request capacity."""

import asyncio
from orinoco.runtime_settings import get_runtime_setting

# One generation runs at a time. A fixed number of additional chat requests may
# wait; excess requests are rejected instead of accumulating indefinitely.
MAX_PENDING_GENERATIONS = int(get_runtime_setting("limits.max_pending_generations"))
if not 0 <= MAX_PENDING_GENERATIONS <= 32:
    raise RuntimeError("ORINOCO_MAX_PENDING_GENERATIONS must be between 0 and 32.")

generation_lock = asyncio.Semaphore(1)
generation_capacity = asyncio.BoundedSemaphore(MAX_PENDING_GENERATIONS + 1)
