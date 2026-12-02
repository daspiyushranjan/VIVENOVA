import asyncio
import weakref
from typing import Dict

# Weak map keyed by event loop so pytest/multiple loops never encounter cross-loop Lock errors.
_loop_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[str, asyncio.Lock]]" = weakref.WeakKeyDictionary()


def get_ticket_lock(ticket_id: str) -> asyncio.Lock:
    """Returns a per-ticket asyncio.Lock bound to the currently running event loop."""
    loop = asyncio.get_running_loop()
    bucket = _loop_locks.get(loop)
    if bucket is None:
        bucket = {}
        _loop_locks[loop] = bucket
    lock = bucket.get(ticket_id)
    if lock is None:
        lock = asyncio.Lock()
        bucket[ticket_id] = lock
    return lock
