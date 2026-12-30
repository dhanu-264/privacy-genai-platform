"""The request pipeline shared by chat, embeddings and document summarisation.

auth -> rate limit -> validation -> PII redaction -> routing -> inference
     -> output inspection -> controlled restoration
"""
import asyncio
import json
import logging
import math
import re
import time
from collections import Counter

from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError

from ..core.authentication import authenticate
from ..core.authorization import PERMISSIONS
from ..database import RateLimitConfig, RequestRecord, Tenant
from ..errors import APIError
from ..observability import metrics
from ..observability.tracing import Timer, tracer
from ..privacy.anonymizer import Anonymizer, BlockedByPolicy
from ..privacy.deanonymizer import restore
from ..privacy.output_guard import OutputBlocked, inspect_output
from .tenant_service import load_policy
from .usage_service import save_request

log = logging.getLogger("gateway")
PARTIAL = re.compile(r"<[A-Z_]*\d*$")


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 3.5)


class Run:
    """State of one inference request, from authentication to the audit record."""

    def __init__(self, request: Request, endpoint: str):
        self.request, self.state = request, request.app.state
        self.id = request.state.request_id
        self.timer = Timer(self.id)
        self.record = RequestRecord(
            id=self.id, endpoint=endpoint, status="failed", http_status=500, auth_status="failed",
            rate_limit_status="not_checked", pii_status="not_checked", pii_counts={},
            prompt_tokens=0, completion_tokens=0, simulated=False, model="", principal="",
            application="", error_code="")
        self.lease = None
        self.used_tokens = 0
        self.counts: Counter = Counter()
        self.finished = False
        self.tracking = False
        self.usage_estimated = False

    async def admit(self, body_model):
        """Authentication, authorization, rate limiting and input validation."""
        with self.timer.stage("authentication"):
            principal = await authenticate(self.request)
        self.principal = principal
        self.record.principal, self.record.application = principal.label, principal.application
        self.record.auth_status = "authenticated"
        with self.timer.stage("authorization"):
            if "inference" not in PERMISSIONS.get(principal.role, set()):
                raise APIError(403, "forbidden", "Your role does not permit inference")
            requested = self.request.headers.get("x-tenant-id")
            tenant_id = principal.tenant_id or requested
            if principal.tenant_id and requested and requested != principal.tenant_id:
                raise APIError(403, "tenant_mismatch", "Credentials do not belong to that tenant")
            async with self.state.db.session() as s:
                tenant = await s.get(Tenant, tenant_id) if tenant_id else None
                if not tenant or not tenant.active:
                    raise APIError(400, "tenant_required", "A valid X-Tenant-ID is required")
                self.limits = await s.get(RateLimitConfig, tenant.id) or RateLimitConfig(
                    tenant_id=tenant.id, requests_per_minute=60, daily_token_quota=200_000,
                    max_concurrent=8, max_tokens_per_request=1024, allowed_models=[])
                self.policy = await load_policy(s, tenant.id)
            self.tenant_id = self.record.tenant_id = tenant.id

        raw = None
        if not self.request.headers.get("content-type", "").startswith("multipart/"):
            try:
                raw = await self.request.json()
            except ValueError:
                pass
        raw = raw if isinstance(raw, dict) else None
        # The reservation is estimated before validation so invalid floods are still limited.
        cap = self.limits.max_tokens_per_request
        wanted = raw.get("max_completion_tokens") or raw.get("max_tokens") if raw else None
        self.max_tokens = min(wanted, cap) if isinstance(wanted, int) and wanted > 0 else cap
        size = estimate_tokens(json.dumps(raw.get("messages") or raw.get("input") or "")) if raw else (
            int(self.request.headers.get("content-length") or 0) // 4)
        embeddings = self.record.endpoint == "embeddings"
        with self.timer.stage("rate_limit"):
            try:
                self.lease = await self.state.limiter.acquire(
                    self.tenant_id, self.id, self.limits, size + (0 if embeddings else self.max_tokens))
            except APIError as exc:
                self.record.rate_limit_status = exc.code
                raise
        self.record.rate_limit_status = "allowed"
        metrics.INFLIGHT.inc()
        self.tracking = True

        with self.timer.stage("validation"):
            try:
                body = body_model.model_validate(raw)
            except ValidationError as exc:
                fields = sorted({".".join(str(p) for p in e["loc"][:3]) for e in exc.errors()})
                raise APIError(400, "invalid_request", f"Invalid fields: {', '.join(fields)[:200] or 'body'}")
        return body

    def redact(self, texts: list[str]) -> list[str]:
        if sum(map(len, texts)) > self.state.settings.max_prompt_chars:
            raise APIError(413, "prompt_too_large", "Prompt exceeds the character limit")
        self.redacting = True
        header = self.request.headers.get("x-pii-redaction", "").lower()
        if header == "off":
            if not self.policy.allow_client_disable:
                raise APIError(403, "redaction_required", "Tenant policy does not allow disabling redaction")
            self.redacting = False
            self.record.pii_status = "disabled"
        self.anonymizer = Anonymizer(self.state.detector, self.policy)
        if not self.redacting:
            return texts
        with self.timer.stage("pii_detection"):
            try:
                out = [self.anonymizer.redact(t) for t in texts]
            except BlockedByPolicy as exc:
                self.note_pii(exc.counts, "input")
                self.record.pii_status = "blocked"
                raise APIError(400, "pii_blocked", f"Request blocked: {exc.entity} is not permitted") from None
        self.note_pii(self.anonymizer.counts, "input")
        self.record.pii_status = "detected" if self.anonymizer.counts else "clean"
        return out

    def note_pii(self, counts: Counter, stage: str) -> None:
        self.counts.update(counts)
        self.record.pii_counts = dict(self.counts)
        for entity, n in counts.items():
            metrics.PII.labels(entity, stage).inc(n)

    async def route(self, name: str):
        with self.timer.stage("routing"):
            async with self.state.db.session() as s:
                self.model = await self.state.router.resolve(s, name, self.limits.allowed_models)
        self.record.model = self.model.name
        self.record.simulated = self.model.backend == "demo"
        return self.model

    async def vault_put(self):
        with self.timer.stage("prompt_processing"):
            await self.state.vault.put(self.tenant_id, self.id, self.anonymizer.mapping)

    def inspect(self, text: str) -> str:
        with self.timer.stage("output_inspection"):
            if not self.redacting:
                return text
            try:
                text, found = inspect_output(text, self.state.detector, self.policy)
            except OutputBlocked as exc:
                self.note_pii(exc.counts, "output")
                raise APIError(422, "output_blocked", "Model output was blocked by privacy policy") from None
            self.note_pii(found, "output")
        return text

    async def restore(self, text: str) -> str:
        with self.timer.stage("restoration"):
            mapping = await self.state.vault.get(self.tenant_id, self.id)
            return restore(text, mapping, self.policy)

    def fail(self, exc: Exception) -> APIError:
        if not isinstance(exc, APIError):
            log.error("unhandled pipeline error", exc_info=exc, extra={"fields": {"request_id": self.id}})
            exc = APIError(500, "internal_error", "Internal server error")
        self.record.error_code = exc.code
        self.record.http_status = exc.status
        self.record.status = "blocked" if exc.status in (401, 403, 429) or exc.code in (
            "pii_blocked", "output_blocked") else "failed"
        return exc

    def succeed(self):
        self.record.status, self.record.http_status = "success", 200

    async def finish(self):
        if self.finished:
            return
        self.finished = True
        if self.lease:
            await self.lease.release(self.used_tokens)
            await self.state.vault.delete(self.tenant_id, self.id)
        if self.tracking:
            metrics.INFLIGHT.dec()
        self.record.timings = self.timer.stages
        self.record.total_ms = self.timer.total_ms
        await save_request(self.state, self.record)

    def info(self, preview: str | None = None) -> dict:
        data = {"request_id": self.id, "model": self.record.model, "simulated": self.record.simulated,
                "latency_ms": self.timer.total_ms, "ttft_ms": self.record.ttft_ms,
                "usage_estimated": self.usage_estimated,
                "timings": self.timer.stages,
                "pii": {"status": self.record.pii_status, "categories": dict(self.counts)}}
        if preview is not None and self.request.headers.get("x-include-privacy-preview") == "true":
            data["redacted_prompt_preview"] = preview[:4000]
        return data


class Generation:
    """Consumes a backend stream while recording inference timings and token usage."""

    def __init__(self, run: Run, messages: list[dict], params: dict):
        self.run = run
        self.messages, self.params = messages, params
        self.finish_reason, self.prompt_tokens, self.completion_tokens = "stop", None, None
        self.pieces: list[str] = []

    async def __aiter__(self):
        run, began = self.run, time.perf_counter()
        # If the client leaves mid-stream the full reservation stays charged.
        run.used_tokens = estimate_tokens("".join(m["content"] for m in self.messages)) + run.max_tokens
        backend = run.state.router.backend(run.model)
        span = tracer.start_span("model_inference", record_exception=False, set_status_on_exception=False,
                                 attributes={"gateway.request_id": run.id})
        try:
            async for chunk in backend.stream(run.model, self.messages, self.params):
                if chunk.text:
                    if run.record.ttft_ms is None:
                        run.record.ttft_ms = round((time.perf_counter() - began) * 1000, 2)
                    self.pieces.append(chunk.text)
                self.finish_reason = chunk.finish_reason or self.finish_reason
                self.prompt_tokens = chunk.prompt_tokens or self.prompt_tokens
                self.completion_tokens = chunk.completion_tokens or self.completion_tokens
                yield chunk.text
        finally:
            elapsed = round((time.perf_counter() - began) * 1000, 2)
            run.record.inference_ms = run.timer.stages["model_inference"] = elapsed
            span.end()
            if self.prompt_tokens is None:
                self.prompt_tokens = estimate_tokens("".join(m["content"] for m in self.messages))
            run.usage_estimated = self.completion_tokens is None
            if self.completion_tokens is None:  # servers without usage support
                self.completion_tokens = estimate_tokens("".join(self.pieces))
            run.record.prompt_tokens = self.prompt_tokens
            run.record.completion_tokens = self.completion_tokens
            run.used_tokens = self.prompt_tokens + self.completion_tokens

    @property
    def usage(self) -> dict:
        return {"prompt_tokens": self.prompt_tokens, "completion_tokens": self.completion_tokens,
                "total_tokens": self.prompt_tokens + self.completion_tokens}


def error_response(exc: APIError, run: Run) -> JSONResponse:
    return JSONResponse(exc.body(), exc.status, headers=exc.headers)


def _chunk(run: Run, delta: dict, finish=None, **extra) -> str:
    body = {"id": "chatcmpl-" + run.id, "object": "chat.completion.chunk", "created": int(time.time()),
            "model": run.record.model,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}], **extra}
    return f"data: {json.dumps(body)}\n\n"


def _usage_event(run: Run, generation: Generation) -> str:
    body = {"id": "chatcmpl-" + run.id, "object": "chat.completion.chunk", "created": int(time.time()),
            "model": run.record.model, "choices": [], "usage": generation.usage}
    return f"data: {json.dumps(body)}\n\n"


async def complete(run: Run, body, messages: list[dict], post=None):
    """Redact, route, infer, inspect, restore. Returns an HTTP response."""
    redacted = run.redact([m["content"] for m in messages])
    safe = [{"role": m["role"], "content": t} for m, t in zip(messages, redacted)]
    preview = "\n\n".join(f"{m['role']}: {m['content']}" for m in safe) if run.redacting else None
    await run.route(body.model)
    await run.vault_put()
    params = {k: v for k, v in (("temperature", body.temperature), ("top_p", body.top_p),
                                ("seed", body.seed), ("stop", body.stop)) if v is not None}
    params["max_tokens"] = run.max_tokens
    generation = Generation(run, safe, params)
    headers = {"X-Inference-Mode": "simulated" if run.record.simulated else "model"}

    # Inspection needs the whole answer, so inspected streams are buffered before release.
    live = body.stream and (not run.redacting or run.policy.output_inspection == "off") and not post
    if live:
        return await _live_stream(run, body, generation, headers, preview)

    async for _ in generation:
        pass
    text = run.inspect("".join(generation.pieces))
    if post:
        text = post(text)
    text = await run.restore(text)
    run.succeed()
    info = run.info(preview)

    if not body.stream:
        return JSONResponse({
            "id": "chatcmpl-" + run.id, "object": "chat.completion", "created": int(time.time()),
            "model": run.record.model, "usage": generation.usage, "x_gateway": info,
            "choices": [{"index": 0, "finish_reason": generation.finish_reason,
                         "message": {"role": "assistant", "content": text}}]}, headers=headers)

    await run.finish()

    async def buffered():
        yield _chunk(run, {"role": "assistant", "content": ""})
        for piece in re.findall(r"\s*\S+\s*", text) or [text]:
            yield _chunk(run, {"content": piece})
        yield _chunk(run, {}, generation.finish_reason, x_gateway=info)
        if (body.stream_options or {}).get("include_usage"):
            yield _usage_event(run, generation)
        yield "data: [DONE]\n\n"

    return StreamingResponse(buffered(), media_type="text/event-stream", headers=headers)


async def _live_stream(run: Run, body, generation: Generation, headers, preview):
    """Token-by-token relay; placeholders split across chunks are held until complete."""
    mapping = await run.state.vault.get(run.tenant_id, run.id)
    source = generation.__aiter__()
    first = await anext(source, "")  # surface backend failures as a real HTTP status

    async def events():
        buffer = first
        try:
            yield _chunk(run, {"role": "assistant", "content": ""})
            while True:
                held = PARTIAL.search(buffer)
                cut = held.start() if held and len(buffer) - held.start() < 24 else len(buffer)
                if cut:
                    yield _chunk(run, {"content": restore(buffer[:cut], mapping, run.policy)})
                    buffer = buffer[cut:]
                piece = await anext(source, None)
                if piece is None:
                    break
                buffer += piece
            if buffer:
                yield _chunk(run, {"content": restore(buffer, mapping, run.policy)})
            run.succeed()
            yield _chunk(run, {}, generation.finish_reason, x_gateway=run.info(preview))
            if (body.stream_options or {}).get("include_usage"):
                yield _usage_event(run, generation)
            yield "data: [DONE]\n\n"
        except Exception as exc:
            yield f"data: {json.dumps(run.fail(exc).body())}\n\n"
        finally:
            if run.record.status != "success" and not run.record.error_code:
                run.fail(APIError(499, "client_disconnected", "Client disconnected"))
            await source.aclose()
            await asyncio.shield(run.finish())

    run.streaming = True
    return StreamingResponse(events(), media_type="text/event-stream", headers=headers)


async def execute(request: Request, endpoint: str, handler):
    """Wrap a handler so every outcome is recorded exactly once."""
    run = Run(request, endpoint)
    run.streaming = False
    try:
        response = await handler(run)
        if not run.streaming:
            run.succeed()
    except Exception as exc:
        response = error_response(run.fail(exc), run)
    if not run.streaming:
        await run.finish()
    return response
