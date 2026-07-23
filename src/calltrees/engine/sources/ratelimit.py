"""Adaptive pacing for a service that documents no rate limit.

Fixed-rate limiting needs a number nobody has. AIMD -- additive increase,
multiplicative decrease -- finds it empirically: creep upward while requests
succeed, halve on every 429. It is the same control law TCP uses for
congestion, and it converges just under the real ceiling without being told
what the ceiling is.
"""

from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass

__all__ = ["AdaptiveLimiter", "LimiterStats"]


@dataclass
class LimiterStats:
    requests: int = 0
    throttles: int = 0
    waited_seconds: float = 0.0


class AdaptiveLimiter:
    """A token bucket whose refill rate adapts to observed throttling.

    Thread-safe: several workers may hold one limiter, which is the point --
    the pacing has to be global, not per-worker.
    """

    def __init__(
        self,
        start_rate: float = 2.0,
        min_rate: float = 0.2,
        max_rate: float = 25.0,
        burst: float = 4.0,
        increase: float = 0.5,
        successes_per_step: int = 12,
        sleeper=time.sleep,
        clock=time.monotonic,
    ):
        if start_rate <= 0 or min_rate <= 0:
            raise ValueError("rates must be positive")

        self.min_rate = min_rate
        self.max_rate = max_rate
        self.increase = increase
        self.successes_per_step = successes_per_step
        self.stats = LimiterStats()

        # injected so tests can run instantly and deterministically
        self._sleep = sleeper
        self._clock = clock

        self._rate = start_rate
        self._burst = burst
        self._tokens = burst
        self._last = clock()
        self._pause_until = 0.0
        self._streak = 0
        self._lock = threading.Lock()

    @property
    def rate(self) -> float:
        return self._rate

    def acquire(self) -> None:
        """Block until a request may go out."""
        while True:
            with self._lock:
                now = self._clock()
                if now >= self._pause_until:
                    elapsed = now - self._last
                    self._tokens = min(self._burst, self._tokens + elapsed * self._rate)
                    self._last = now
                    if self._tokens >= 1.0:
                        self._tokens -= 1.0
                        self.stats.requests += 1
                        return
                    wait = (1.0 - self._tokens) / self._rate
                else:
                    wait = self._pause_until - now

            wait = min(wait, 0.5)  # wake up periodically so a lifted pause is noticed
            self.stats.waited_seconds += wait
            self._sleep(wait)

    def sleep(self, seconds: float) -> None:
        """Sleep through the limiter, so tests can substitute the clock."""
        self.stats.waited_seconds += seconds
        self._sleep(seconds)

    def on_success(self) -> None:
        """Creep the rate up after a run of clean requests."""
        with self._lock:
            self._streak += 1
            if self._streak >= self.successes_per_step:
                self._streak = 0
                self._rate = min(self.max_rate, self._rate + self.increase)

    def on_throttle(self, retry_after: float | None = None) -> float:
        """Halve the rate, pause the bucket, and report how long to sleep.

        Jitter matters: without it, every worker that got a 429 retries at the
        same instant and trips the limit again in lockstep.
        """
        with self._lock:
            self.stats.throttles += 1
            self._streak = 0
            self._rate = max(self.min_rate, self._rate / 2.0)
            delay = retry_after if retry_after is not None else 1.0 / self._rate
            delay += random.uniform(0.0, delay * 0.25)
            self._pause_until = max(self._pause_until, self._clock() + delay)
            return delay
