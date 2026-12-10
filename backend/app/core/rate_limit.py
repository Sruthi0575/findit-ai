"""Sliding-window rate limiter dependency for FastAPI authentication routes."""

import time
from collections import defaultdict
from fastapi import HTTPException, Request, status


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int = 15, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, list[float]] = defaultdict(list)

    async def __call__(self, request: Request) -> None:
        forwarded_for = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        client_ip = forwarded_for or (request.client.host if request.client else "unknown")
        key = f"{request.url.path}:{client_ip}"
        now = time.monotonic()
        cutoff = now - self.window_seconds

        timestamps = [ts for ts in self._buckets[key] if ts > cutoff]
        if len(timestamps) >= self.max_requests:
            retry_after = max(1, int(self.window_seconds - (now - timestamps[0])) + 1)
            self._buckets[key] = timestamps
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many authentication attempts. Please try again in {retry_after} seconds.",
                headers={"Retry-After": str(retry_after)},
            )

        timestamps.append(now)
        self._buckets[key] = timestamps


auth_rate_limiter = SlidingWindowRateLimiter(max_requests=15, window_seconds=60)
