"""Request-size limit, security headers and structured access logging (pure ASGI)."""
import json
import logging
import time
import uuid

log = logging.getLogger("gateway")

HEADERS = [(b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"),
           (b"referrer-policy", b"no-referrer"), (b"cache-control", b"no-store"),
           (b"x-api-version", b"1")]


class JsonFormatter(logging.Formatter):
    def format(self, record):
        entry = {"ts": self.formatTime(record), "level": record.levelname,
                 "logger": record.name, "msg": record.getMessage()}
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["exception_type"] = record.exc_info[0].__name__  # never the message
        return json.dumps(entry)


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for noisy in ("httpx", "httpcore", "openai", "presidio-analyzer"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


class GatewayMiddleware:
    def __init__(self, app, max_bytes: int, max_upload_bytes: int):
        self.app, self.max_bytes, self.max_upload = app, max_bytes, max_upload_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = "req_" + uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        limit = self.max_upload if scope["path"].endswith("/loan-summary") else self.max_bytes
        started, status = time.perf_counter(), 500

        async def reply_too_large():
            body = json.dumps({"error": {"message": "Request body too large", "code":
                                         "request_too_large", "type": "invalid_request_error"}})
            await send({"type": "http.response.start", "status": 413,
                        "headers": [(b"content-type", b"application/json"), *HEADERS]})
            await send({"type": "http.response.body", "body": body.encode()})

        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            size += len(message.get("body", b""))
            if size > limit:
                return await reply_too_large()
            chunks.append(message.get("body", b""))
            if not message.get("more_body"):
                break
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()

        async def wrapped(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [*message.get("headers", []), *HEADERS,
                                      (b"x-request-id", request_id.encode())]
            await send(message)

        try:
            await self.app(scope, replay, wrapped)
        finally:
            # Path only: query strings and bodies are never logged.
            log.info("request", extra={"fields": {
                "request_id": request_id, "method": scope["method"], "path": scope["path"],
                "status": status, "duration_ms": round((time.perf_counter() - started) * 1000, 1)}})
