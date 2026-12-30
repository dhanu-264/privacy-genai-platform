"""SQLAlchemy models and async session management."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Integer, String,
                        UniqueConstraint)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def uid() -> str:
    return uuid4().hex


def now() -> datetime:
    return datetime.now(timezone.utc)


TS = DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(String(120), unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"))
    tenant_id: Mapped[str | None] = mapped_column(ForeignKey("tenants.id"), nullable=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ApiKey(Base):
    __tablename__ = "api_keys"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    application: Mapped[str] = mapped_column(String(80))
    prefix: Mapped[str] = mapped_column(String(16))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)
    expires_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)


class ModelEntry(Base):
    __tablename__ = "model_registry"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    family: Mapped[str] = mapped_column(String(60), default="unknown")
    parameter_count: Mapped[str] = mapped_column(String(30), default="unknown")
    quantization: Mapped[str] = mapped_column(String(30), default="unknown")
    model_format: Mapped[str] = mapped_column(String(20), default="GGUF")
    memory_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    backend: Mapped[str] = mapped_column(String(20))  # llama_cpp | vllm | demo
    endpoint: Mapped[str] = mapped_column(String(300), default="")
    upstream_name: Mapped[str] = mapped_column(String(200), default="")
    supports_embeddings: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="unknown")
    last_checked: Mapped[datetime | None] = mapped_column(TS, nullable=True)


class RateLimitConfig(Base):
    __tablename__ = "rate_limit_configurations"
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    requests_per_minute: Mapped[int] = mapped_column(Integer, default=60)
    daily_token_quota: Mapped[int] = mapped_column(Integer, default=200_000)
    max_concurrent: Mapped[int] = mapped_column(Integer, default=8)
    max_tokens_per_request: Mapped[int] = mapped_column(Integer, default=1024)
    allowed_models: Mapped[list] = mapped_column(JSON, default=list)  # empty = all enabled


class PrivacyPolicy(Base):
    __tablename__ = "privacy_policies"
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    config: Mapped[dict] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(TS, default=now)


class RequestRecord(Base):
    """Sanitised request metadata. There is deliberately no prompt/response column."""
    __tablename__ = "request_metadata"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(TS, default=now, index=True)
    tenant_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    principal: Mapped[str] = mapped_column(String(80), default="")
    application: Mapped[str] = mapped_column(String(80), default="")
    model: Mapped[str] = mapped_column(String(80), default="")
    endpoint: Mapped[str] = mapped_column(String(60), default="")
    status: Mapped[str] = mapped_column(String(16), index=True)  # success | failed | blocked
    http_status: Mapped[int] = mapped_column(Integer)
    error_code: Mapped[str] = mapped_column(String(60), default="")
    auth_status: Mapped[str] = mapped_column(String(16), default="")
    rate_limit_status: Mapped[str] = mapped_column(String(24), default="")
    pii_status: Mapped[str] = mapped_column(String(16), default="")
    pii_counts: Mapped[dict] = mapped_column(JSON, default=dict)
    timings: Mapped[dict] = mapped_column(JSON, default=dict)
    total_ms: Mapped[float] = mapped_column(Float, default=0)
    inference_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    ttft_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str] = mapped_column(String(40))  # ISO text so the MAC is reproducible
    tenant_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(80))
    category: Mapped[str] = mapped_column(String(16))  # request | admin | security
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str] = mapped_column(String(80), default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


class UsageStat(Base):
    __tablename__ = "usage_statistics"
    __table_args__ = (UniqueConstraint("tenant_id", "day", "model"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(32), index=True)
    day: Mapped[str] = mapped_column(String(10))
    model: Mapped[str] = mapped_column(String(80))
    requests: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    pii_detections: Mapped[int] = mapped_column(Integer, default=0)


class BenchmarkResult(Base):
    __tablename__ = "benchmark_results"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)
    model_name: Mapped[str] = mapped_column(String(80))
    precision: Mapped[str] = mapped_column(String(10))  # FP16 | INT8 | INT4
    metrics: Mapped[dict] = mapped_column(JSON)
    dataset_hash: Mapped[str] = mapped_column(String(64))
    hardware: Mapped[str] = mapped_column(String(200))


class DetectionFeedback(Base):
    """Reviewer corrections. Stores categories only, never the text in question."""
    __tablename__ = "detection_feedback"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)
    tenant_id: Mapped[str] = mapped_column(String(32), index=True)
    reviewer: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str] = mapped_column(String(20))  # false_positive | false_negative
    request_id: Mapped[str] = mapped_column(String(40), default="")


class Database:
    def __init__(self, url: str):
        self.engine = create_async_engine(url, pool_pre_ping=True)
        self.session: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine, expire_on_commit=False)

    async def create_all(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def dispose(self) -> None:
        await self.engine.dispose()
