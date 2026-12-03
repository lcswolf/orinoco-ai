"""Shared local model generation coordination and bounded request capacity."""

import asyncio

# One generation runs at a time. A fixed number of additional chat requests may
# wait; excess requests are rejected instead of accumulating indefinitely.
MAX_PENDING_GENERATIONS = 8
generation_lock = asyncio.Semaphore(1)
generation_capacity = asyncio.BoundedSemaphore(MAX_PENDING_GENERATIONS + 1)


def configure_generation_capacity(max_pending: int) -> None:
    """Apply the administrator-configured queue capacity before serving requests."""
    global MAX_PENDING_GENERATIONS, generation_capacity
    if type(max_pending) is not int or not 0 <= max_pending <= 32:
        raise ValueError("Maximum pending generations must be between 0 and 32.")
    MAX_PENDING_GENERATIONS = max_pending
    generation_capacity = asyncio.BoundedSemaphore(max_pending + 1)
