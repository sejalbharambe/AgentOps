"""Rate limiting with pluggable storage.

- Default: in-process memory limiter (single backend instance only — local dev).
- Production distributed mode: set REDIS_URL and every instance shares counters
  in Redis, so limits hold across multiple backend instances.

Keys are always namespaced by category (auth / ingest / api) AND identity, so
unrelated endpoints never share a counter. If Redis is configured but
unreachable, the limiter fails OPEN (availability over strictness) and logs a
warning — document this tradeoff; tighten if your threat model requires it.

Identity guidance (handled in main.py):
- auth:     client IP (TCP peer, or X-Forwarded-For only if TRUST_PROXY_HEADERS)
- ingest:   sha256 of the presented API key (never the raw key)
- api:      verified user id when available, else client IP
"""
import logging, time
from typing import Optional

log = logging.getLogger("agentops.ratelimit")


class InMemoryLimiter:
    def __init__(self):
        self._buckets: dict = {}

    def check(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int, int]:
        now = time.time()
        window = int(now // window_seconds)
        k = (key, window)
        count = self._buckets.get(k, 0) + 1
        self._buckets[k] = count
        if len(self._buckets) > 10000:  # opportunistic prune of old windows
            cutoff = window - 2
            for kk in [x for x in self._buckets if x[1] < cutoff][:5000]:
                self._buckets.pop(kk, None)
        allowed = count <= limit
        remaining = max(0, limit - count)
        retry_after = int(window_seconds - (now - window * window_seconds)) + 1
        return allowed, remaining, retry_after


class RedisLimiter:
    def __init__(self, client):
        self.client = client

    def check(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int, int]:
        now = int(time.time())
        window = now // window_seconds
        rkey = f"agentops:rl:{key}:{window}"
        try:
            pipe = self.client.pipeline()
            pipe.incr(rkey)
            pipe.expire(rkey, window_seconds)
            count, _ = pipe.execute()
        except Exception as exc:  # fail open, but be loud in logs
            log.warning("redis rate limiter unavailable, failing open: %s", type(exc).__name__)
            return True, limit, 0
        allowed = count <= limit
        retry_after = window_seconds - (now - window * window_seconds)
        return allowed, max(0, limit - count), retry_after


def build_limiter(redis_url: str = ""):
    """Return a RedisLimiter when REDIS_URL is set, else the in-memory limiter."""
    if redis_url:
        try:
            import redis  # redis-py, optional in local dev
            client = redis.Redis.from_url(redis_url, socket_connect_timeout=2, decode_responses=True)
            return RedisLimiter(client)
        except Exception as exc:
            log.warning("REDIS_URL set but redis unavailable (%s); falling back to in-memory limiter", type(exc).__name__)
    return InMemoryLimiter()


# Module-level limiter used by the ASGI middleware; tests may replace it.
limiter = build_limiter()
