"""
Request rate limiting — ScheduleIQ 2.0 Phase 5C item 13.

A minimal, configurable fixed-window limiter for the Copilot endpoint
specifically (the one genuinely expensive analytical request this
phase adds) — scoped per (authenticated user, project), never a global
limit that would let one project's heavy use starve another's.

SINGLE-PROCESS LIMITATION, explicitly disclosed: this uses Django's
default cache backend (LocMemCache unless settings.py configures
something else), which is PER-PROCESS — a multi-worker/multi-process
production deployment would need a SHARED cache backend (Redis,
Memcached) for this limit to be enforced consistently across workers.
That is a future production-readiness requirement, not implemented
here — documented, not silently assumed to already work correctly at
that scale.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from django.conf import settings
from django.core.cache import cache

DEFAULT_LIMIT = 20
DEFAULT_WINDOW_SECONDS = 60


def check_rate_limit(
    scope_key: str, limit: Optional[int] = None, window_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    """`scope_key` should already encode every dimension that must be
    scoped separately (e.g. f'copilot:{user.id}:{project.id}') — this
    function doesn't build the key itself, so callers stay explicit
    about what IS and ISN'T shared across a rate-limit window."""
    limit = limit if limit is not None else getattr(settings, 'COPILOT_RATE_LIMIT', DEFAULT_LIMIT)
    window_seconds = window_seconds if window_seconds is not None else getattr(settings, 'COPILOT_RATE_LIMIT_WINDOW_SECONDS', DEFAULT_WINDOW_SECONDS)
    cache_key = f'rate_limit:{scope_key}'

    # cache.add is atomic (sets only if absent) — avoids a race between
    # two concurrent first-requests-in-a-window both thinking they're
    # the first and resetting each other's count.
    cache.add(cache_key, 0, timeout=window_seconds)
    try:
        current_count = cache.incr(cache_key)
    except ValueError:
        # The key expired between add() and incr() under heavy
        # concurrency — safe to treat as a fresh window.
        cache.set(cache_key, 1, timeout=window_seconds)
        current_count = 1

    return {
        'allowed': current_count <= limit, 'limit': limit, 'windowSeconds': window_seconds,
        'currentCount': current_count, 'remaining': max(0, limit - current_count),
    }
