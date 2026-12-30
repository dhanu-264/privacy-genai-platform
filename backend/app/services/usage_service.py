"""Persist sanitised request metadata, usage counters, metrics and audit events."""
from sqlalchemy.dialects import postgresql, sqlite

from ..database import RequestRecord, UsageStat, now
from ..observability import metrics


async def add_usage(session, tenant_id: str, model: str, prompt: int, completion: int, pii: int):
    insert = (postgresql if session.bind.dialect.name == "postgresql" else sqlite).insert
    values = dict(tenant_id=tenant_id, day=now().date().isoformat(), model=model, requests=1,
                  prompt_tokens=prompt, completion_tokens=completion, pii_detections=pii)
    stmt = insert(UsageStat).values(**values)
    await session.execute(stmt.on_conflict_do_update(
        index_elements=["tenant_id", "day", "model"],
        set_={k: getattr(UsageStat, k) + values[k]
              for k in ("requests", "prompt_tokens", "completion_tokens", "pii_detections")}))


async def save_request(state, record: RequestRecord) -> None:
    pii_total = sum(record.pii_counts.values())
    async with state.db.session() as s, s.begin():
        s.add(record)
        if record.tenant_id and record.status == "success":
            await add_usage(s, record.tenant_id, record.model, record.prompt_tokens,
                            record.completion_tokens, pii_total)
    # "model" is only set once routing succeeded, so label cardinality stays bounded.
    model = record.model or "none"
    metrics.REQUESTS.labels(model, record.status).inc()
    metrics.LATENCY.labels(model).observe(record.total_ms / 1000)
    if record.inference_ms is not None:
        metrics.INFERENCE.labels(model).observe(record.inference_ms / 1000)
        metrics.TOKENS.labels(model, "prompt").inc(record.prompt_tokens)
        metrics.TOKENS.labels(model, "completion").inc(record.completion_tokens)
    if record.ttft_ms is not None:
        metrics.TTFT.labels(model).observe(record.ttft_ms / 1000)
    await state.audit.record(
        actor=record.principal or "anonymous",
        category="security" if record.status == "blocked" else "request",
        action=record.endpoint, target=record.id, tenant_id=record.tenant_id,
        details={"status": record.status, "http_status": record.http_status,
                 "error": record.error_code, "model": record.model,
                 "application": record.application, "pii": record.pii_counts})
