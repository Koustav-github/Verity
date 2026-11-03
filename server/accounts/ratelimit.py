import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    """Counts hits per key in this process.

    Enough while the API runs as one instance, which is the only way it runs today. More than
    one instance would need these counts in a shared store, or each would allow the full limit.
    """

    # Keys built from request data accumulate, so idle ones are swept now and then.
    _SWEEP_EVERY_SECONDS = 300

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._hits = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_sweep = clock()
        self._longest_window = 0

    def hit(self, key, *, limit, window):
        """Record an attempt. False means the caller is over the limit."""
        now = self._clock()
        with self._lock:
            self._longest_window = max(self._longest_window, window)
            if now - self._last_sweep > self._SWEEP_EVERY_SECONDS:
                self._sweep(now)

            hits = self._hits[key]
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def blocked(self, key, *, limit, window):
        """Whether this key is at its limit, without counting this check as an attempt."""
        now = self._clock()
        with self._lock:
            self._longest_window = max(self._longest_window, window)
            hits = self._hits.get(key)
            if hits is None:
                return False
            while hits and hits[0] <= now - window:
                hits.popleft()
            return len(hits) >= limit

    def record(self, key):
        with self._lock:
            self._hits[key].append(self._clock())

    def _sweep(self, now):
        cutoff = now - self._longest_window
        for key in [k for k, hits in self._hits.items() if not hits or hits[-1] <= cutoff]:
            del self._hits[key]
        self._last_sweep = now
