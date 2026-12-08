"""Request-level security: anonymous client identity, CSRF guard, rate limits, headers.

This application has no user accounts yet. Each browser gets a random,
HttpOnly, SameSite=Strict client id cookie, and transcription jobs are scoped
to it, so one browser cannot read or delete another browser's transcripts. When
you add real authentication, return the authenticated user's id from
`client_id()` instead, and every transcription endpoint inherits it.
"""

from __future__ import annotations

import secrets
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

COOKIE = "app_client"
CSRF_HEADER = "x-requested-with"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


class ClientIdentityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        cid = request.cookies.get(COOKIE)
        new = cid is None or len(cid) != 43
        if new:
            cid = secrets.token_urlsafe(32)
        request.state.client_id = cid

        if request.url.path.startswith("/api/") and request.method in UNSAFE:
            # Cross-site forms cannot set custom headers, and cross-origin scripts
            # trigger a CORS preflight for them, which we do not allow.
            if request.headers.get(CSRF_HEADER) != "fetch":
                return Response('{"detail":{"code":"csrf","message":"Missing request header."}}',
                                status_code=403, media_type="application/json")  # fmt: skip

        response = await call_next(request)
        if new:
            response.set_cookie(
                COOKIE, cid, httponly=True, samesite="strict",
                secure=request.url.scheme == "https", max_age=60 * 60 * 24 * 365,
            )  # fmt: skip
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        # The microphone may only be used by this origin.
        response.headers.setdefault("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
        return response


def client_id(request: Request) -> str:
    return request.state.client_id


class RateLimiter:
    """Sliding-window limiter keyed by client id. In-process; use Redis when running several API replicas."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            raise HTTPException(
                429,
                {"code": "rate_limited", "message": "Too many transcription requests. Please wait a moment."},
                headers={"Retry-After": str(int(60 - (now - q[0])) + 1)},
            )
        q.append(now)
