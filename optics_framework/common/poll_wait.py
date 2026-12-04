"""The pause between a web lookup's polls. A step can install a waiter that spends the pause on something useful
(reading the screen) and ends the lookup early once that found the element."""
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

# Called with the seconds to pause and the seconds left before the deadline; returns True when the lookup should give
# up because the element was found elsewhere.
Waiter = Callable[[float, float], bool]

_waiter: ContextVar[Waiter | None] = ContextVar("poll_waiter", default=None)
# Called after a poll that missed; True ends the lookup's wait, because what the step is for was found another way.
Check = Callable[[], bool]

_checks: ContextVar[tuple[Check, ...]] = ContextVar("poll_checks", default=())


@contextmanager
def during(waiter: Waiter) -> Iterator[None]:
    """Inside, the web lookups of this context pause through ``waiter``."""
    token = _waiter.set(waiter)
    try:
        yield
    finally:
        _waiter.reset(token)


@contextmanager
def checking(check: Check) -> Iterator[None]:
    """Inside, the web lookups of this context run ``check`` after each poll that missed, before the pause."""
    token = _checks.set((*_checks.get(), check))
    try:
        yield
    finally:
        _checks.reset(token)


def _give_up(interval: float, deadline: float) -> bool:
    """After a poll that missed: True once ``deadline`` (``time.monotonic``) has passed, a check is met or the waiter
    found the element; otherwise pause and return False. Without a waiter the pause is ``interval``, as before; a
    waiter's pause stops at the deadline."""
    left = deadline - time.monotonic()
    if left <= 0 or any(check() for check in _checks.get()):
        return True
    waiter = _waiter.get()
    if waiter is None:
        time.sleep(interval)
        return False
    return waiter(min(interval, left), left)


class Looks:
    """The pauses of one web lookup. When a screen read or a check ends the wait early, the page gets one more look, so
    a page element that appeared meanwhile still wins over what ended the wait."""

    def __init__(self, interval: float, deadline: float):
        self._interval, self._deadline, self._last = interval, deadline, False

    def over(self) -> bool:
        """After a look that missed: True when the lookup should return nothing."""
        if self._last:
            return True
        if not _give_up(self._interval, self._deadline):
            return False
        if time.monotonic() >= self._deadline:
            return True
        self._last = True
        return False
