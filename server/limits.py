"""Limits that keep one visitor from using up a public server.

A whole class can share one address on campus Wi-Fi, so the limit on ordinary requests is loose
and the one on starting queues is tight. Counts are kept in memory, so each server process has its own.
"""

import json
import time
from collections import Counter

BIGGEST_BODY = 4096


class Window:
    """Counts per address, starting over every `seconds`."""

    def __init__(self, most, seconds):
        self.most = most
        self.seconds = seconds
        self._current = None
        self._counts = Counter()

    def allow(self, address):
        current = time.monotonic() // self.seconds
        if current != self._current:
            self._current = current
            self._counts.clear()
        self._counts[address] += 1
        return self._counts[address] <= self.most


class Limits:
    """ASGI middleware. It answers before the request body is read."""

    def __init__(self, app, per_minute, queues_per_hour, screens, address_header=None):
        self.app = app
        self.requests = Window(per_minute, 60)
        self.queues = Window(queues_per_hour, 3600)
        self.most_screens = screens
        self.screens = 0
        # Behind a proxy every request comes from the proxy. Only name a header the proxy always overwrites.
        self.address_header = address_header.lower().encode() if address_header else None

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket") or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        address = headers.get(self.address_header) or (scope["client"] or ("unknown",))[0]
        allowed = self.requests.allow(address)

        if scope["type"] == "websocket":
            if not allowed or self.screens >= self.most_screens:
                await receive()
                return await send({"type": "websocket.close", "code": 1013})
            self.screens += 1
            try:
                return await self.app(scope, receive, send)
            finally:
                self.screens -= 1

        if not allowed:
            return await refuse(send, 429, "Too many requests. Wait a minute and try again.")
        if scope["method"] in ("POST", "PUT", "PATCH"):
            length = headers.get(b"content-length", b"0")
            if b"transfer-encoding" in headers or not length.isdigit() or int(length) > BIGGEST_BODY:
                return await refuse(send, 413, "That request is too big.")
            if scope["path"].rstrip("/") == "/api/queues" and not self.queues.allow(address):
                return await refuse(send, 429, "Too many new queues from here. Try again in an hour.")
        await self.app(scope, receive, send)


async def refuse(send, status, detail):
    body = json.dumps({"detail": detail}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
