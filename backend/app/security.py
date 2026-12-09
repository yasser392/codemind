"""Keeps other websites open in the user's browser away from the local API."""

import re
import time
from collections import defaultdict, deque

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.errors import error_response

_BODY_METHODS = {"POST", "PUT", "PATCH"}


class LocalBoundaryMiddleware:
    """Checks Host (DNS rebinding), Origin (cross-site calls) and body type (simple forms)."""

    def __init__(
        self, app: ASGIApp, *, allowed_hosts: list[str], frontend_origins: list[str]
    ) -> None:
        self.app = app
        self.allowed_hosts = {host.lower() for host in allowed_hosts}
        self.frontend_origins = set(frontend_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host = headers.get("host", "").rsplit(":", 1)[0].lower()
        if host not in self.allowed_hosts:
            response = error_response(400, "invalid_host", "This host name is not allowed.")
            await response(scope, receive, send)
            return
        origin = headers.get("origin")
        own_origin = f"{scope['scheme']}://{headers.get('host', '')}"  # the /docs page
        if origin is not None and origin not in self.frontend_origins | {own_origin}:
            response = error_response(403, "invalid_origin", "This origin is not allowed.")
            await response(scope, receive, send)
            return
        content_type = headers.get("content-type", "").split(";")[0].strip().lower()
        if scope["method"] in _BODY_METHODS and content_type != "application/json":
            response = error_response(415, "json_required", "Send the request as JSON.")
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


_LIMITED = re.compile(
    r"^/api/(repositories/analyze|providers/validate|repositories/[^/]+/(chat|issues|documentation))$"
)
_SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cache-control", b"no-store"),
]


class HardeningMiddleware:
    """Security headers on every response, a request size limit, and a per-client rate
    limit on the endpoints that download code or call a language model."""

    def __init__(self, app: ASGIApp, *, max_body_bytes: int, per_minute: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.per_minute = per_minute
        self.calls: dict[str, deque[float]] = defaultdict(deque)

    def _retry_after(self, client: str) -> int:
        """Seconds to wait, or 0 when the call may go ahead (and is then counted)."""
        now = time.monotonic()
        window = self.calls[client]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= self.per_minute:
            return max(1, int(60 - (now - window[0])) + 1)
        window.append(now)
        return 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"
                ]
                message["headers"] = headers + _SECURITY_HEADERS
            await send(message)

        if scope["method"] == "POST" and _LIMITED.match(scope["path"]):
            client = (scope.get("client") or ("unknown", 0))[0]
            wait = self._retry_after(client)
            if wait:
                response = error_response(
                    429, "rate_limited", f"Too many requests. Try again in {wait} s."
                )
                response.headers["Retry-After"] = str(wait)
                await response(scope, receive, send_with_headers)
                return

        declared = Headers(scope=scope).get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > self.max_body_bytes:
            await self._too_large(scope, receive, send_with_headers)
            return

        if declared is None and scope["method"] in _BODY_METHODS:
            # No declared length: read the body here, up to the limit, then pass it on.
            messages: list[Message] = []
            size = 0
            while True:
                message = await receive()
                messages.append(message)
                if message["type"] != "http.request":
                    break
                size += len(message.get("body", b""))
                if size > self.max_body_bytes:
                    await self._too_large(scope, receive, send_with_headers)
                    return
                if not message.get("more_body", False):
                    break

            async def replay() -> Message:
                return messages.pop(0) if messages else await receive()

            await self.app(scope, replay, send_with_headers)
            return

        await self.app(scope, receive, send_with_headers)

    async def _too_large(self, scope: Scope, receive: Receive, send: Send) -> None:
        kib = self.max_body_bytes // 1024
        response = error_response(413, "body_too_large", f"The request is larger than {kib} KiB.")
        await response(scope, receive, send)
