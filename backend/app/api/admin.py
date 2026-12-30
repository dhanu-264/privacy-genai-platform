"""Management API. Every route declares a permission and applies tenant scoping."""
import csv
import io
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update

from ..core.authentication import (CurrentPrincipal, Principal, hash_password, issue_token,
                                   new_api_key, verify_password)
from ..core.authorization import PERMISSIONS, ROLES, require, scope
from ..database import (ApiKey, AuditEvent, BenchmarkResult, DetectionFeedback, ModelEntry,
                        Organization, PrivacyPolicy, RateLimitConfig, RequestRecord, Tenant,
                        UsageStat, User, now)
from ..errors import APIError
from ..inference.model_router import assert_private_endpoint
from ..observability import metrics
from ..privacy.anonymizer import Anonymizer, BlockedByPolicy
from ..privacy.policies import ENTITIES, Policy
from ..services.tenant_service import create_tenant, load_policy

router = APIRouter(tags=["admin"])
SAFE_LABEL = r"^[A-Za-z0-9 _.\-]+$"


def row(obj, *exclude) -> dict:
    out = {}
    for c in obj.__table__.columns:
        if c.name not in exclude:
            value = getattr(obj, c.name)
            if isinstance(value, datetime):
                value = (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()
            out[c.name] = value
    return out


def db(request: Request):
    return request.app.state.db.session()


async def audit(request, principal, action, target="", tenant_id=None, **details):
    await request.app.state.audit.record(actor=principal.label, category="admin", action=action,
                                         target=target, tenant_id=tenant_id, details=details)


def one_tenant(principal: Principal, requested: str | None) -> str:
    tenant = scope(principal, requested)
    if not tenant:
        raise APIError(400, "tenant_required", "tenant_id is required")
    return tenant


# ---------- authentication ----------
class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


@router.post("/auth/login")
async def login(body: Login, request: Request):
    state = request.app.state
    email = body.email.strip().lower()
    client = request.client.host if request.client else "unknown"
    await state.limiter.hit(f"login:ip:{client}", 30)
    await state.limiter.hit(f"login:user:{email}", 10)
    async with db(request) as s:
        user = (await s.execute(select(User).where(User.email == email))).scalar()
    if not verify_password(body.password, user.password_hash if user else None) or not user.active:
        await state.audit.record(actor="anonymous", category="security", action="login.failed",
                                 target=user.id if user else "", tenant_id=user.tenant_id if user else None)
        raise APIError(401, "invalid_credentials", "Incorrect email or password")
    await state.audit.record(actor=f"user:{user.id[:12]}", category="security", action="login.success",
                             target=user.id, tenant_id=user.tenant_id)
    return {"access_token": issue_token(user, state.settings), "token_type": "bearer"}


@router.get("/me")
async def me(request: Request, principal=CurrentPrincipal):
    if principal.kind != "user":
        raise APIError(403, "forbidden", "Dashboard users only")
    async with db(request) as s:
        user = await s.get(User, principal.id)
        tenants = select(Tenant).order_by(Tenant.created_at)
        if principal.tenant_id:
            tenants = tenants.where(Tenant.id == principal.tenant_id)
        names = [{"id": t.id, "name": t.name} for t in (await s.execute(tenants)).scalars()]
    return {"email": user.email, "role": user.role, "tenant_id": user.tenant_id,
            "permissions": sorted(PERMISSIONS[user.role]), "tenants": names,
            "demo_mode": request.app.state.settings.demo_mode,
            "environment": request.app.state.settings.environment}


# ---------- usage, overview, analytics ----------
async def records(request, tenant, hours, limit=20000):
    since = now() - timedelta(hours=hours)
    q = select(RequestRecord).where(RequestRecord.created_at >= since)
    if tenant:
        q = q.where(RequestRecord.tenant_id == tenant)
    async with db(request) as s:
        return list((await s.execute(q.order_by(RequestRecord.created_at.desc()).limit(limit))).scalars())


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    k = (len(ordered) - 1) * p / 100
    lo = int(k)
    hi = min(lo + 1, len(ordered) - 1)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo), 2)


def timeseries(rows, hours):
    step = 60 if hours <= 1 else 900 if hours <= 24 else 6 * 3600
    buckets = defaultdict(list)
    for r in rows:
        ts = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)
        buckets[int(ts.timestamp()) // step * step].append(r)
    end = int(now().timestamp()) // step * step
    out = []
    for t in range(end - hours * 3600 + step, end + 1, step):
        group = buckets.get(t, [])
        latency = [r.total_ms for r in group]
        out.append({"time": datetime.fromtimestamp(t, timezone.utc).isoformat(), "requests": len(group),
                    "errors": sum(r.status == "failed" for r in group),
                    "rpm": round(len(group) / (step / 60), 2),
                    "p50": percentile(latency, 50), "p95": percentile(latency, 95)})
    return out


def summary(rows) -> dict:
    status = Counter(r.status for r in rows)
    ok = [r for r in rows if r.status == "success"]
    latency = [r.total_ms for r in ok]
    ttft = [r.ttft_ms for r in ok if r.ttft_ms is not None]
    gen_ms = sum(r.inference_ms or 0 for r in ok)
    completion = sum(r.completion_tokens for r in ok)
    return {"total": len(rows), "successful": status["success"], "failed": status["failed"],
            "blocked": status["blocked"], "pii_detections": sum(sum(r.pii_counts.values()) for r in rows),
            "avg_latency_ms": round(sum(latency) / len(latency), 2) if latency else None,
            "p50_ms": percentile(latency, 50), "p95_ms": percentile(latency, 95),
            "p99_ms": percentile(latency, 99), "ttft_p50_ms": percentile(ttft, 50),
            "tokens": sum(r.prompt_tokens + r.completion_tokens for r in rows),
            "tokens_per_second": round(completion / (gen_ms / 1000), 1) if gen_ms else None,
            "error_rate": round(status["failed"] / len(rows), 4) if rows else 0,
            "simulated_requests": sum(r.simulated for r in rows)}


@router.get("/overview")
async def overview(request: Request, tenant_id: str | None = None, hours: int = Query(24, ge=1, le=720),
                   principal=require("dashboard:read")):
    tenant = scope(principal, tenant_id)
    rows = await records(request, tenant, hours)
    async with db(request) as s:
        models = list((await s.execute(select(ModelEntry))).scalars())
    enabled = [m for m in models if m.enabled]
    return {"summary": summary(rows), "series": timeseries(rows, hours),
            "models": [{"name": k, "value": v} for k, v in Counter(r.model or "not routed" for r in rows).items()],
            "statuses": [{"name": k, "value": v} for k, v in Counter(r.status for r in rows).items()],
            "recent": [row(r, "timings") for r in rows[:8]],
            "model_availability": {"available": sum(m.status == "available" for m in enabled),
                                   "enabled": len(enabled),
                                   "models": [{"name": m.name, "status": m.status, "backend": m.backend}
                                              for m in enabled]},
            "system": metrics.system_stats(),
            "concurrent": int(metrics.INFLIGHT._value.get()),
            "truncated": len(rows) >= 20000}


@router.get("/usage")
async def usage(request: Request, tenant_id: str | None = None, days: int = Query(30, ge=1, le=365),
                principal=require("dashboard:read")):
    tenant = scope(principal, tenant_id)
    q = select(UsageStat).where(UsageStat.day >= (now() - timedelta(days=days)).date().isoformat())
    if tenant:
        q = q.where(UsageStat.tenant_id == tenant)
    async with db(request) as s:
        return {"usage": [row(u, "id") for u in (await s.execute(q.order_by(UsageStat.day))).scalars()]}


@router.get("/analytics")
async def analytics(request: Request, tenant_id: str | None = None, hours: int = Query(24, ge=1, le=720),
                    principal=require("dashboard:read")):
    tenant = scope(principal, tenant_id)
    rows = await records(request, tenant, hours)
    by_model = defaultdict(list)
    for r in rows:
        if r.model:
            by_model[r.model].append(r)
    async with db(request) as s:
        benches = (await s.execute(select(BenchmarkResult).order_by(BenchmarkResult.created_at.desc()))).scalars()
        benchmarks = [row(b) for b in benches]
    return {"summary": summary(rows), "series": timeseries(rows, hours),
            "by_model": [{"model": k, **summary(v)} for k, v in by_model.items()],
            "system": metrics.system_stats(), "concurrent": int(metrics.INFLIGHT._value.get()),
            "benchmarks": benchmarks}


# ---------- traces ----------
@router.get("/requests")
async def list_requests(request: Request, tenant_id: str | None = None, model: str | None = None,
                        status: str | None = None, pii: str | None = None, application: str | None = None,
                        q: str | None = None, start: datetime | None = None, end: datetime | None = None,
                        limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                        principal=require("audit:read")):
    tenant = scope(principal, tenant_id)
    R = RequestRecord
    candidates = ((tenant, lambda v: R.tenant_id == v), (model, lambda v: R.model == v),
                  (status, lambda v: R.status == v), (pii, lambda v: R.pii_status == v),
                  (application, lambda v: R.application == v), (q, lambda v: R.id.contains(v)),
                  (start, lambda v: R.created_at >= v), (end, lambda v: R.created_at <= v))
    filters = [build(value) for value, build in candidates if value]
    async with db(request) as s:
        total = (await s.execute(select(func.count()).select_from(R).where(*filters))).scalar()
        rows = (await s.execute(select(R).where(*filters).order_by(R.created_at.desc())
                                .limit(limit).offset(offset))).scalars()
        return {"total": total, "items": [row(r) for r in rows]}


@router.get("/requests/{request_id}")
async def get_request(request_id: str, request: Request, principal=require("audit:read")):
    async with db(request) as s:
        record = await s.get(RequestRecord, request_id)
    if not record or (principal.tenant_id and record.tenant_id != principal.tenant_id):
        raise APIError(404, "not_found", "Resource not found")
    return row(record)


# ---------- audit ----------
async def audit_rows(request, principal, tenant_id, category, action, actor, model, status, pii,
                     application, start, end, limit, offset):
    tenant = scope(principal, tenant_id)
    A = AuditEvent
    d = A.details
    utc = lambda v: v.astimezone(timezone.utc).isoformat()
    candidates = ((tenant, lambda v: A.tenant_id == v), (category, lambda v: A.category == v),
                  (action, lambda v: A.action.contains(v)), (actor, lambda v: A.actor.contains(v)),
                  (model, lambda v: d["model"].as_string() == v),
                  (status, lambda v: d["status"].as_string() == v),
                  (application, lambda v: d["application"].as_string() == v),
                  (start, lambda v: A.ts >= utc(v)), (end, lambda v: A.ts <= utc(v)))
    filters = [build(value) for value, build in candidates if value]
    async with db(request) as s:
        rows = [row(e) for e in (await s.execute(
            select(A).where(*filters).order_by(A.seq.desc()).limit(10000 if pii else limit)
            .offset(0 if pii else offset))).scalars()]
    if pii:
        rows = [e for e in rows if bool(e["details"].get("pii")) == (pii == "detected")][offset:offset + limit]
    return rows


@router.get("/audit")
async def list_audit(request: Request, tenant_id: str | None = None, category: str | None = None,
                     action: str | None = None, actor: str | None = None, model: str | None = None,
                     status: str | None = None, pii: str | None = None, application: str | None = None,
                     start: datetime | None = None, end: datetime | None = None,
                     limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                     principal=require("audit:read")):
    return {"items": await audit_rows(request, principal, tenant_id, category, action, actor, model,
                                      status, pii, application, start, end, limit, offset)}


def csv_safe(value):
    text = json.dumps(value) if isinstance(value, dict) else str(value if value is not None else "")
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t") else text


@router.get("/audit/export")
async def export_audit(request: Request, tenant_id: str | None = None, category: str | None = None,
                       model: str | None = None, status: str | None = None, pii: str | None = None,
                       application: str | None = None, start: datetime | None = None,
                       end: datetime | None = None, format: Literal["csv", "json"] = "csv",
                       principal=require("audit:read")):
    rows = await audit_rows(request, principal, tenant_id, category, None, None, model, status, pii,
                            application, start, end, 10000, 0)
    await audit(request, principal, "audit.export", tenant_id=principal.tenant_id, records=len(rows))
    if format == "json":
        return Response(json.dumps(rows, indent=2), media_type="application/json",
                        headers={"Content-Disposition": "attachment; filename=audit.json"})
    out = io.StringIO()
    fields = ["seq", "ts", "tenant_id", "actor", "category", "action", "target", "details", "hash"]
    writer = csv.writer(out)
    writer.writerow(fields)
    writer.writerows([[csv_safe(r[f]) for f in fields] for r in rows])
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=audit.csv"})


@router.get("/audit/verify")
async def verify_audit(request: Request, principal=require("audit:read")):
    if principal.tenant_id:  # the chain spans all tenants
        raise APIError(403, "forbidden", "Organisation-wide role required")
    return await request.app.state.audit.verify()


# ---------- models ----------
class ModelIn(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.:\-/]+$")
    family: str = Field("unknown", max_length=60)
    parameter_count: str = Field("unknown", max_length=30)
    quantization: str = Field("unknown", max_length=30)
    model_format: str = Field("GGUF", max_length=20)
    memory_mb: int | None = Field(None, ge=0)
    backend: Literal["llama_cpp", "vllm"]
    endpoint: str = Field(max_length=300)
    upstream_name: str = Field("", max_length=200)
    supports_embeddings: bool = False


class ModelPatch(BaseModel):
    family: str | None = Field(None, max_length=60)
    parameter_count: str | None = Field(None, max_length=30)
    quantization: str | None = Field(None, max_length=30)
    memory_mb: int | None = Field(None, ge=0)
    endpoint: str | None = Field(None, max_length=300)
    upstream_name: str | None = Field(None, max_length=200)
    supports_embeddings: bool | None = None
    enabled: bool | None = None
    is_default: bool | None = None


@router.get("/models")
async def admin_models(request: Request, principal=require("dashboard:read")):
    manage = "models:manage" in PERMISSIONS[principal.role]
    async with db(request) as s:
        rows = (await s.execute(select(ModelEntry).order_by(ModelEntry.name))).scalars()
        return {"items": [row(m, *(() if manage else ("endpoint",))) for m in rows]}


async def check_endpoint(request, url):
    await assert_private_endpoint(url, request.app.state.extra_hosts)


@router.post("/models", status_code=201)
async def register_model(body: ModelIn, request: Request, principal=require("models:manage")):
    await check_endpoint(request, body.endpoint)
    async with db(request) as s, s.begin():
        if (await s.execute(select(ModelEntry).where(ModelEntry.name == body.name))).scalar():
            raise APIError(409, "conflict", "A model with that name exists")
        model = ModelEntry(**body.model_dump())
        s.add(model)
    await audit(request, principal, "model.register", model.id, name=model.name, backend=model.backend)
    return row(model)


@router.patch("/models/{model_id}")
async def update_model(model_id: str, body: ModelPatch, request: Request, principal=require("models:manage")):
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if "endpoint" in changes:
        await check_endpoint(request, changes["endpoint"])
    async with db(request) as s, s.begin():
        model = await s.get(ModelEntry, model_id)
        if not model:
            raise APIError(404, "not_found", "Resource not found")
        if changes.get("is_default"):
            await s.execute(update(ModelEntry).values(is_default=False))
        for key, value in changes.items():
            setattr(model, key, value)
    await audit(request, principal, "model.update", model_id, fields=sorted(changes))
    return row(model)


@router.post("/models/{model_id}/health")
async def model_health(model_id: str, request: Request, principal=require("models:manage")):
    async with db(request) as s, s.begin():
        model = await s.get(ModelEntry, model_id)
        if not model:
            raise APIError(404, "not_found", "Resource not found")
        ok = await request.app.state.router.check(model)
    await audit(request, principal, "model.health_check", model_id, available=ok)
    return row(model)


class BenchmarkIn(BaseModel):
    model_name: str = Field(max_length=80, pattern=r"^[A-Za-z0-9_.:\-/ ]+$")
    precision: Literal["FP16", "INT8", "INT4"]
    metrics: dict[str, float | int | None]
    dataset_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    hardware: str = Field(max_length=200)


@router.post("/benchmarks", status_code=201)
async def add_benchmark(body: BenchmarkIn, request: Request, principal=require("models:manage")):
    async with db(request) as s, s.begin():
        result = BenchmarkResult(**body.model_dump())
        s.add(result)
    await audit(request, principal, "benchmark.import", result.id, model=result.model_name)
    return row(result)


# ---------- privacy ----------
@router.get("/privacy/policy")
async def get_policy(request: Request, tenant_id: str | None = None, principal=require("dashboard:read")):
    tenant = one_tenant(principal, tenant_id)
    async with db(request) as s:
        return {"tenant_id": tenant, "policy": (await load_policy(s, tenant)).model_dump()}


@router.put("/privacy/policy")
async def put_policy(body: Policy, request: Request, tenant_id: str | None = None,
                     principal=require("policy:manage")):
    tenant = one_tenant(principal, tenant_id)
    try:
        policy = body.validated()
    except ValueError:
        raise APIError(400, "invalid_request", "Unknown entity type") from None
    async with db(request) as s, s.begin():
        if not await s.get(Tenant, tenant):
            raise APIError(404, "not_found", "Resource not found")
        existing = await s.get(PrivacyPolicy, tenant)
        if existing:
            existing.config, existing.version = policy.model_dump(), existing.version + 1
            existing.updated_at = now()
        else:
            s.add(PrivacyPolicy(tenant_id=tenant, config=policy.model_dump()))
    await audit(request, principal, "policy.update", tenant, tenant_id=tenant,
                disabled=[k for k, v in policy.entities.items() if not v.enabled],
                output_inspection=policy.output_inspection, client_disable=policy.allow_client_disable)
    return {"tenant_id": tenant, "policy": policy.model_dump()}


class Preview(BaseModel):
    text: str = Field(min_length=1, max_length=10000)


@router.post("/privacy/preview")
async def preview(body: Preview, request: Request, tenant_id: str | None = None,
                  principal=require("inference")):
    """Nothing here is stored or logged. Original values are not echoed back."""
    tenant = one_tenant(principal, tenant_id)
    state = request.app.state
    await state.limiter.hit(f"preview:{principal.id}", 60)
    async with db(request) as s:
        policy = await load_policy(s, tenant)
    anonymizer = Anonymizer(state.detector, policy)
    try:
        redacted = anonymizer.redact(body.text)
    except BlockedByPolicy as exc:
        return {"blocked": True, "entity": exc.entity, "redacted": "", "detections": []}
    found = state.detector.detect(body.text, policy)
    return {"blocked": False, "redacted": redacted, "categories": dict(anonymizer.counts),
            "detections": [{"entity": d.entity, "score": d.score, "length": d.end - d.start} for d in found]}


@router.get("/privacy/stats")
async def privacy_stats(request: Request, tenant_id: str | None = None, hours: int = Query(168, ge=1, le=720),
                        principal=require("dashboard:read")):
    tenant = scope(principal, tenant_id)
    rows = await records(request, tenant, hours)
    counts = Counter()
    for r in rows:
        counts.update(r.pii_counts)
    q = select(DetectionFeedback).order_by(DetectionFeedback.created_at.desc()).limit(100)
    if tenant:
        q = q.where(DetectionFeedback.tenant_id == tenant)
    async with db(request) as s:
        feedback = [row(f) for f in (await s.execute(q)).scalars()]
    return {"entities": ENTITIES, "counts": [{"name": k, "value": v} for k, v in counts.most_common()],
            "requests_with_pii": sum(bool(r.pii_counts) for r in rows), "feedback": feedback}


class FeedbackIn(BaseModel):
    entity_type: Literal["PERSON", "EMAIL", "PHONE", "PAN", "AADHAAR", "ACCOUNT", "CARD", "ADDRESS",
                         "MEDICAL_ID", "IFSC", "DOB", "PASSPORT"]
    kind: Literal["false_positive", "false_negative"]
    request_id: str = Field("", pattern=r"^(req_[0-9a-f]{32})?$")


@router.post("/privacy/feedback", status_code=201)
async def feedback(body: FeedbackIn, request: Request, tenant_id: str | None = None,
                   principal=require("inference")):
    tenant = one_tenant(principal, tenant_id)
    async with db(request) as s, s.begin():
        item = DetectionFeedback(tenant_id=tenant, reviewer=principal.label, **body.model_dump())
        s.add(item)
    await audit(request, principal, "privacy.feedback", item.id, tenant_id=tenant,
                entity=body.entity_type, kind=body.kind)
    return row(item)


# ---------- API keys ----------
class KeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=SAFE_LABEL)
    application: str = Field(min_length=1, max_length=80, pattern=SAFE_LABEL)
    tenant_id: str | None = None
    expires_days: int | None = Field(90, ge=1, le=730)


@router.get("/keys")
async def list_keys(request: Request, tenant_id: str | None = None, principal=require("keys:manage")):
    tenant = scope(principal, tenant_id)
    q = select(ApiKey).order_by(ApiKey.created_at.desc())
    if tenant:
        q = q.where(ApiKey.tenant_id == tenant)
    async with db(request) as s:
        return {"items": [row(k, "key_hash") for k in (await s.execute(q)).scalars()]}


@router.post("/keys", status_code=201)
async def create_key(body: KeyIn, request: Request, principal=require("keys:manage")):
    tenant = one_tenant(principal, body.tenant_id)
    secret, prefix, digest = new_api_key(request.app.state.settings)
    async with db(request) as s, s.begin():
        if not await s.get(Tenant, tenant):
            raise APIError(404, "not_found", "Resource not found")
        key = ApiKey(tenant_id=tenant, name=body.name, application=body.application, prefix=prefix,
                     key_hash=digest,
                     expires_at=now() + timedelta(days=body.expires_days) if body.expires_days else None)
        s.add(key)
    await audit(request, principal, "api_key.create", key.id, tenant_id=tenant, application=body.application)
    return {**row(key, "key_hash"), "secret": secret}  # shown exactly once


@router.delete("/keys/{key_id}")
async def revoke_key(key_id: str, request: Request, principal=require("keys:manage")):
    async with db(request) as s, s.begin():
        key = await s.get(ApiKey, key_id)
        if not key or (principal.tenant_id and key.tenant_id != principal.tenant_id):
            raise APIError(404, "not_found", "Resource not found")
        key.active = False
    await audit(request, principal, "api_key.revoke", key_id, tenant_id=key.tenant_id)
    return {"revoked": True}


# ---------- tenants and quotas ----------
class TenantIn(BaseModel):
    name: str = Field(min_length=2, max_length=120, pattern=SAFE_LABEL)


class TenantPatch(BaseModel):
    active: bool


class Limits(BaseModel):
    requests_per_minute: int = Field(ge=1, le=100000)
    daily_token_quota: int = Field(ge=1, le=2_000_000_000)
    max_concurrent: int = Field(ge=1, le=10000)
    max_tokens_per_request: int = Field(ge=1, le=32768)
    allowed_models: list[str] = Field(default_factory=list, max_length=100)


@router.get("/tenants")
async def list_tenants(request: Request, principal=require("dashboard:read")):
    q = select(Tenant).order_by(Tenant.created_at)
    if principal.tenant_id:
        q = q.where(Tenant.id == principal.tenant_id)
    async with db(request) as s:
        out = []
        for t in (await s.execute(q)).scalars():
            limits = await s.get(RateLimitConfig, t.id)
            out.append({**row(t), "limits": row(limits, "tenant_id") if limits else None})
        return {"items": out}


@router.post("/tenants", status_code=201)
async def add_tenant(body: TenantIn, request: Request, principal=require("tenants:manage")):
    async with db(request) as s, s.begin():
        if (await s.execute(select(Tenant).where(Tenant.name == body.name))).scalar():
            raise APIError(409, "conflict", "A tenant with that name exists")
        org = (await s.execute(select(Organization))).scalars().first()
        tenant = await create_tenant(s, org.id, body.name)
    await audit(request, principal, "tenant.create", tenant.id, tenant_id=tenant.id)
    return row(tenant)


@router.patch("/tenants/{tenant_id}")
async def patch_tenant(tenant_id: str, body: TenantPatch, request: Request,
                       principal=require("tenants:manage")):
    async with db(request) as s, s.begin():
        tenant = await s.get(Tenant, tenant_id)
        if not tenant:
            raise APIError(404, "not_found", "Resource not found")
        tenant.active = body.active
    await audit(request, principal, "tenant.update", tenant_id, tenant_id=tenant_id, active=body.active)
    return row(tenant)


@router.put("/tenants/{tenant_id}/limits")
async def put_limits(tenant_id: str, body: Limits, request: Request, principal=require("tenants:manage")):
    async with db(request) as s, s.begin():
        if not await s.get(Tenant, tenant_id):
            raise APIError(404, "not_found", "Resource not found")
        await s.merge(RateLimitConfig(tenant_id=tenant_id, **body.model_dump()))
    await audit(request, principal, "limits.update", tenant_id, tenant_id=tenant_id, **body.model_dump())
    return body


# ---------- users ----------
class UserIn(BaseModel):
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=12, max_length=200)
    role: Literal[ROLES]
    tenant_id: str | None = None


class UserPatch(BaseModel):
    active: bool | None = None
    role: Literal[ROLES] | None = None


def check_grant(principal: Principal, role: str, tenant_id: str | None):
    if principal.tenant_id and (role == "platform_admin" or tenant_id != principal.tenant_id):
        raise APIError(403, "forbidden", "You cannot grant access beyond your tenant")
    if role == "platform_admin" and tenant_id:
        raise APIError(400, "invalid_request", "platform_admin cannot be tenant bound")
    if role in ("tenant_admin", "developer") and not tenant_id:
        raise APIError(400, "invalid_request", "That role requires a tenant")


@router.get("/users")
async def list_users(request: Request, principal=require("users:manage")):
    q = select(User).order_by(User.email)
    if principal.tenant_id:
        q = q.where(User.tenant_id == principal.tenant_id)
    async with db(request) as s:
        return {"items": [row(u, "password_hash") for u in (await s.execute(q)).scalars()]}


@router.post("/users", status_code=201)
async def add_user(body: UserIn, request: Request, principal=require("users:manage")):
    tenant = body.tenant_id or principal.tenant_id
    check_grant(principal, body.role, tenant)
    async with db(request) as s, s.begin():
        if tenant and not await s.get(Tenant, tenant):
            raise APIError(404, "not_found", "Resource not found")
        if (await s.execute(select(User).where(User.email == body.email.lower()))).scalar():
            raise APIError(409, "conflict", "That email is already registered")
        org = (await s.execute(select(Organization))).scalars().first()
        user = User(org_id=org.id, tenant_id=tenant, email=body.email.lower(), role=body.role,
                    password_hash=hash_password(body.password))
        s.add(user)
    await audit(request, principal, "user.create", user.id, tenant_id=tenant, role=body.role)
    return row(user, "password_hash")


@router.patch("/users/{user_id}")
async def patch_user(user_id: str, body: UserPatch, request: Request, principal=require("users:manage")):
    if user_id == principal.id:
        raise APIError(400, "invalid_request", "You cannot modify your own access")
    async with db(request) as s, s.begin():
        user = await s.get(User, user_id)
        if not user or (principal.tenant_id and user.tenant_id != principal.tenant_id):
            raise APIError(404, "not_found", "Resource not found")
        if body.role:
            check_grant(principal, body.role, user.tenant_id)
            user.role = body.role
        if body.active is not None:
            user.active = body.active
    await audit(request, principal, "user.update", user_id, tenant_id=user.tenant_id,
                **body.model_dump(exclude_none=True))
    return row(user, "password_hash")


# ---------- settings and retention ----------
class OrgPatch(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120, pattern=SAFE_LABEL)
    request_retention_days: int | None = Field(None, ge=1, le=3650)


@router.get("/settings")
async def get_settings_view(request: Request, principal=require("dashboard:read")):
    cfg = request.app.state.settings
    async with db(request) as s:
        org = (await s.execute(select(Organization))).scalars().first()
    return {"organization": {"name": org.name,
                             "request_retention_days": org.settings.get("request_retention_days", 90)},
            "runtime": {"environment": cfg.environment, "demo_mode": cfg.demo_mode,
                        "max_request_bytes": cfg.max_request_bytes, "max_upload_bytes": cfg.max_upload_bytes,
                        "max_prompt_chars": cfg.max_prompt_chars, "jwt_ttl_minutes": cfg.jwt_ttl_minutes,
                        "vault_ttl_seconds": cfg.vault_ttl_seconds, "cors_origins": cfg.cors_origins,
                        "inference_timeout_seconds": cfg.inference_timeout_seconds,
                        "spacy_model": cfg.spacy_model, "otel_export": bool(cfg.otlp_endpoint),
                        "raw_prompt_logging": False,
                        "backends": sorted(request.app.state.router.backends),
                        "database": cfg.database_url.split(":")[0], "redis": bool(cfg.redis_url)}}


@router.patch("/settings")
async def patch_settings(body: OrgPatch, request: Request, principal=require("settings:manage")):
    changes = body.model_dump(exclude_none=True)
    async with db(request) as s, s.begin():
        org = (await s.execute(select(Organization))).scalars().first()
        if body.name:
            org.name = body.name
        if body.request_retention_days:
            org.settings = {**org.settings, "request_retention_days": body.request_retention_days}
    await audit(request, principal, "settings.update", **changes)
    return changes


@router.post("/retention/purge")
async def purge(request: Request, principal=require("settings:manage")):
    """Deletes expired request metadata. Audit events are never deleted by the application."""
    async with db(request) as s, s.begin():
        org = (await s.execute(select(Organization))).scalars().first()
        cutoff = now() - timedelta(days=org.settings.get("request_retention_days", 90))
        result = await s.execute(delete(RequestRecord).where(RequestRecord.created_at < cutoff))
    await audit(request, principal, "retention.purge", deleted=result.rowcount)
    return {"deleted": result.rowcount}
