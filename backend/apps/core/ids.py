"""
UUID helpers (decision D4).

Python 3.13's standard library has no uuid7 (it arrives in 3.14), so we build
one here instead of adding a dependency. A UUIDv7 starts with a 48-bit Unix
timestamp in milliseconds, so new rows sort roughly by creation time. That keeps
B-tree index inserts at the "right edge" of the index, which is faster than
random uuid4 inserts on big tables. The rest of the bits are random, so IDs are
still unguessable.

Layout (RFC 9562):
    48 bits  unix_ts_ms
     4 bits  version (0b0111)
    12 bits  rand_a
     2 bits  variant (0b10)
    62 bits  rand_b
"""

from __future__ import annotations

import os
import threading
import time
import uuid

_lock = threading.Lock()
_last_ms = 0
_last_rand_a = 0


def uuid7() -> uuid.UUID:
    """Return a new time-ordered UUIDv7.

    Within the same millisecond we increment ``rand_a`` (a 12-bit counter, per
    RFC 9562 method 1) so IDs created in a burst still sort in creation order.
    """
    global _last_ms, _last_rand_a
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms <= _last_ms:
            ms = _last_ms
            _last_rand_a += 1
            if _last_rand_a > 0xFFF:  # counter overflow: borrow the next millisecond
                ms += 1
                _last_rand_a = int.from_bytes(os.urandom(2), "big") & 0x7FF
        else:
            _last_rand_a = int.from_bytes(os.urandom(2), "big") & 0x7FF
        _last_ms = ms
        rand_a = _last_rand_a

    rand_b = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76
    value |= rand_a << 64
    value |= 0b10 << 62
    value |= rand_b
    return uuid.UUID(int=value)


def new_uuid() -> uuid.UUID:
    """Default for every primary key in the project."""
    return uuid7()
