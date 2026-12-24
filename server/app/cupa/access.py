"""Shared-code checks and the brute-force guard."""

from __future__ import annotations

import hmac
import time
from collections import deque

from ..config import Settings

MIN_GROUP_CODE = 4
MIN_HOST_CODE = 8
_MAX_TRACKED_KEYS = 5_000


def code_matches(expected: str, given: str) -> bool:
    """Constant-time comparison, forgiving about case and surrounding space (typed on a phone)."""
    left, right = expected.strip().casefold(), given.strip().casefold()
    return bool(left) and hmac.compare_digest(left.encode(), right.encode())


def config_problem(settings: Settings) -> str | None:
    """Why the quiz cannot run with this configuration, or ``None``. Never includes a value."""
    roster = settings.cupa_roster
    if len(roster) < 2 or len({name.casefold() for name in roster}) != len(roster):
        return "CUPA_ROSTER needs at least two distinct names"
    if settings.cupa_host_name not in roster:
        return "CUPA_HOST_NAME must be one of the CUPA_ROSTER names"
    if any(c.startswith("#") for c in (settings.cupa_group_code, settings.cupa_host_code)):
        return "a CUPA_* code looks like a comment copied from .env.example"
    if len(settings.cupa_group_code.strip()) < MIN_GROUP_CODE:
        return f"CUPA_GROUP_CODE needs at least {MIN_GROUP_CODE} characters"
    if len(settings.cupa_host_code.strip()) < MIN_HOST_CODE:
        return f"CUPA_HOST_CODE needs at least {MIN_HOST_CODE} characters"
    if code_matches(settings.cupa_group_code, settings.cupa_host_code):
        return "CUPA_HOST_CODE must differ from CUPA_GROUP_CODE"
    return None


class FailureLimiter:
    """Blocks a key after too many *failed* attempts in the window.

    Unlike ``services.rate_limit`` successes are free, because all the players enter at the same
    moment from one hotel address. In-memory, like the login limiter (ADR-003: one process).
    """

    def __init__(self, max_failures: int, window_seconds: float = 60.0) -> None:
        self._max = max_failures
        self._window = window_seconds
        self._failures: dict[str, deque[float]] = {}

    def blocked(self, key: str) -> bool:
        return len(self._recent(key)) >= self._max

    def record_failure(self, key: str) -> None:
        if len(self._failures) >= _MAX_TRACKED_KEYS:
            for stale in [k for k in self._failures if not self._recent(k)]:
                del self._failures[stale]
        self._recent(key)
        self._failures.setdefault(key, deque(maxlen=self._max)).append(time.monotonic())

    def _recent(self, key: str) -> deque[float]:
        bucket = self._failures.get(key)
        if bucket is None:
            return deque()
        cutoff = time.monotonic() - self._window
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        return bucket
