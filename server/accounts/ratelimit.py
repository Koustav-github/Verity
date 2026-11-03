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

    def reserve(self, limits, *, window):
        """Take a slot under every (key, limit), or none of them if any is full. One locked step,
        so two requests can't both see room for the last slot."""
        now = self._clock()
        with self._lock:
            self._longest_window = max(self._longest_window, window)
            if now - self._last_sweep > self._SWEEP_EVERY_SECONDS:
                self._sweep(now)
            for key, limit in limits:
                hits = self._hits[key]
                while hits and hits[0] <= now - window:
                    hits.popleft()
                if len(hits) >= limit:
                    return False
            for key, _limit in limits:
                self._hits[key].append(now)
            return True

    def release(self, limits):
        """Give back slots taken by reserve, for an attempt that turned out not to count."""
        with self._lock:
            for key, _limit in limits:
                if self._hits[key]:
                    self._hits[key].pop()

    def _sweep(self, now):
        cutoff = now - self._longest_window
        for key in [k for k, hits in self._hits.items() if not hits or hits[-1] <= cutoff]:
            del self._hits[key]
        self._last_sweep = now
