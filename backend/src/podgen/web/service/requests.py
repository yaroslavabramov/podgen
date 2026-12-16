"""Admit before reading a body. Keep the slot until the last response byte or disconnect."""

from time import monotonic

from ..http_security import failure


class RequestGate:
    def __init__(self, app, *, traffic, metrics):
        self.app = app
        self.traffic = traffic
        self.metrics = metrics

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = monotonic()
        path = scope["path"].rstrip("/")
        media = path.endswith(("/audio", "/sample", "/media")) or "/download/" in path
        rejected = self.traffic.enter(scope, media=media)
        status = 499

        async def observe(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            if rejected is not None:
                response = failure(*rejected)
                response.headers.update(
                    {
                        "Cache-Control": "no-store",
                        "Referrer-Policy": "no-referrer",
                        "X-Content-Type-Options": "nosniff",
                    }
                )
                return await response(scope, receive, observe)
            return await self.app(scope, receive, observe)
        except Exception:
            status = 500
            raise
        finally:
            if rejected is None:
                self.traffic.leave(media=media)
            self.metrics.record(scope, started, status)
