"""Redis-backed sliding-window rate limit, concurrency cap and daily token quota."""
import time
from datetime import datetime, timezone

from ..errors import APIError

# One atomic script so concurrent requests cannot overshoot any limit.
ACQUIRE = """
local window, inflight, quota = KEYS[1], KEYS[2], KEYS[3]
local now, id, rpm, maxc, reserve, limit = tonumber(ARGV[1]), ARGV[2], tonumber(ARGV[3]),
  tonumber(ARGV[4]), tonumber(ARGV[5]), tonumber(ARGV[6])
redis.call('ZREMRANGEBYSCORE', window, 0, now - 60000)
redis.call('ZREMRANGEBYSCORE', inflight, 0, now - 600000)
if redis.call('ZCARD', window) >= rpm then
  local oldest = redis.call('ZRANGE', window, 0, 0, 'WITHSCORES')
  return {1, 60000 - (now - tonumber(oldest[2] or now))}
end
if redis.call('ZCARD', inflight) >= maxc then return {2, 1000} end
if tonumber(redis.call('GET', quota) or '0') + reserve > limit then return {3, 3600000} end
redis.call('ZADD', window, now, id); redis.call('PEXPIRE', window, 60000)
redis.call('ZADD', inflight, now, id); redis.call('PEXPIRE', inflight, 600000)
redis.call('INCRBY', quota, reserve); redis.call('EXPIRE', quota, 172800)
return {0, 0}
"""
REASONS = {1: ("rate_limit_exceeded", "Requests-per-minute limit exceeded"),
           2: ("concurrency_limit_exceeded", "Too many concurrent requests"),
           3: ("token_quota_exceeded", "Daily token quota exceeded")}


class Lease:
    def __init__(self, limiter, tenant_id, request_id, quota_key, reserved):
        self.limiter, self.tenant_id, self.request_id = limiter, tenant_id, request_id
        self.quota_key, self.reserved, self.done = quota_key, reserved, False

    async def release(self, used_tokens: int) -> None:
        if self.done:
            return
        self.done = True
        redis = self.limiter.redis
        await redis.zrem(f"inflight:{self.tenant_id}", self.request_id)
        await redis.incrby(self.quota_key, used_tokens - self.reserved)


class RateLimiter:
    def __init__(self, redis):
        self.redis = redis

    async def acquire(self, tenant_id, request_id, limits, reserve: int) -> Lease:
        day = datetime.now(timezone.utc).strftime("%Y%m%d")
        quota_key = f"tokens:{tenant_id}:{day}"
        code, retry_ms = await self.redis.eval(
            ACQUIRE, 3, f"rpm:{tenant_id}", f"inflight:{tenant_id}", quota_key,
            int(time.time() * 1000), request_id, limits.requests_per_minute,
            limits.max_concurrent, reserve, limits.daily_token_quota)
        if code:
            name, message = REASONS[int(code)]
            raise APIError(429, name, message,
                           {"Retry-After": str(max(1, int(retry_ms) // 1000))})
        return Lease(self, tenant_id, request_id, quota_key, reserve)

    async def hit(self, key: str, limit: int, window: int = 60) -> None:
        """Simple fixed window, used to slow password guessing."""
        count = await self.redis.incr(key)
        if count == 1:
            await self.redis.expire(key, window)
        if count > limit:
            raise APIError(429, "rate_limit_exceeded", "Too many attempts",
                           {"Retry-After": str(window)})
