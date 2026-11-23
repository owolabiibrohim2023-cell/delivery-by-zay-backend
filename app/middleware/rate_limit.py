"""Simple in-memory rate limiting middleware (per-IP).

A production deployment would move counters to Redis — this implementation
provides baseline protection for local development and small deployments.
"""

import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

WINDOW_SECONDS = 60
MAX_REQUESTS = 120  # generous baseline; tighten per-endpoint as needed


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self._hits: dict[str, deque] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next):
        ip = (request.client.host if request.client else "unknown") or "unknown"
        now = time.time()
        hits = self._hits[ip]
        while hits and hits[0] < now - WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= MAX_REQUESTS:
            return JSONResponse(
                {"detail": "Too many requests — slow down."}, status_code=429
            )
        hits.append(now)
        return await call_next(request)
