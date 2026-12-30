"""Application factory and wiring (dependency injection via app.state)."""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from starlette.exceptions import HTTPException

from .api import admin, chat, embeddings, health, metrics
from .config import Settings, get_settings
from .core.authentication import hash_password
from .core.middleware import GatewayMiddleware, configure_logging
from .core.rate_limiter import RateLimiter
from .database import Database, ModelEntry, Organization, User
from .errors import APIError
from .inference.demo_backend import DemoBackend
from .inference.llama_cpp_backend import LlamaCppBackend
from .inference.model_registry import seed_models
from .inference.model_router import ModelRouter
from .inference.vllm_backend import VLLMBackend
from .observability.audit import AuditLog
from .observability.tracing import configure_tracing
from .privacy.deanonymizer import PlaceholderVault
from .privacy.pii_detector import PIIDetector
from .services.tenant_service import create_tenant

log = logging.getLogger("gateway")


async def bootstrap(state) -> None:
    settings = state.settings
    if not settings.is_production:  # production schema is owned by Alembic
        await state.db.create_all()
    async with state.db.session() as s, s.begin():
        org = (await s.execute(select(Organization))).scalars().first()
        if not org:
            org = Organization(name="Demo Organisation", settings={"request_retention_days": 90})
            s.add(org)
            await s.flush()
            await create_tenant(s, org.id, "Default Tenant")
        if not (await s.execute(select(User))).scalars().first():
            if settings.bootstrap_admin_email and len(settings.bootstrap_admin_password) >= 12:
                s.add(User(org_id=org.id, email=settings.bootstrap_admin_email.lower(),
                           role="platform_admin",
                           password_hash=hash_password(settings.bootstrap_admin_password)))
            else:
                log.warning("no admin created: set BOOTSTRAP_ADMIN_EMAIL and a 12+ char password")
        await seed_models(s, settings)


def create_app(settings: Settings | None = None, *, redis=None, detector=None, transport=None) -> FastAPI:
    settings = settings or get_settings()
    settings.check_production()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging()
        configure_tracing(settings.otlp_endpoint)
        state = app.state
        state.settings = settings
        state.db = Database(settings.database_url)
        if redis is not None:
            state.redis = redis
        elif settings.redis_url:
            from redis.asyncio import from_url
            state.redis = from_url(settings.redis_url)
        else:
            from fakeredis import FakeAsyncRedis
            log.warning("REDIS_URL not set: using in-process store (single worker, development only)")
            state.redis = FakeAsyncRedis()
        state.detector = detector or PIIDetector(settings.spacy_model)
        state.vault = PlaceholderVault(state.redis, settings.vault_key, settings.vault_ttl_seconds)
        state.limiter = RateLimiter(state.redis)
        state.audit = AuditLog(state.db, settings.audit_hmac_key)
        state.extra_hosts = {h.strip() for h in settings.allowed_inference_hosts.split(",") if h.strip()}
        args = (state.extra_hosts, settings.inference_timeout_seconds, transport)
        backends = {"llama_cpp": LlamaCppBackend(*args), "vllm": VLLMBackend(*args)}
        if settings.demo_mode:
            backends["demo"] = DemoBackend()
        state.router = ModelRouter(backends)
        await bootstrap(state)
        async def check_models():
            async with state.db.session() as s, s.begin():
                for model in (await s.execute(select(ModelEntry))).scalars():
                    await state.router.check(model)

        async def monitor():
            while True:
                await asyncio.sleep(30)
                try:
                    await check_models()
                except Exception:
                    log.warning("model health check failed", exc_info=True)

        await check_models()
        task = asyncio.create_task(monitor())
        yield
        task.cancel()
        for backend in backends.values():
            if hasattr(backend, "client"):
                await backend.client.aclose()
        await state.redis.aclose()
        await state.db.dispose()

    docs = None if settings.is_production else "/docs"
    app = FastAPI(title="Privacy-First Enterprise GenAI Gateway", version="1.0.0", lifespan=lifespan,
                  docs_url=docs, redoc_url=None, openapi_url=None if settings.is_production else "/openapi.json")

    @app.exception_handler(APIError)
    async def api_error(_: Request, exc: APIError):
        return JSONResponse(exc.body(), exc.status, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        # FastAPI's default echoes the input back; that could reflect PII into proxies.
        fields = sorted({".".join(str(p) for p in e["loc"][:3]) for e in exc.errors()})
        return JSONResponse(APIError(422, "invalid_request",
                                     "Invalid fields: " + ", ".join(fields)[:300]).body(), 422)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        return JSONResponse(APIError(exc.status_code, "http_error", str(exc.detail)).body(), exc.status_code)

    app.include_router(chat.router)
    app.include_router(embeddings.router)
    app.include_router(health.router)
    app.include_router(metrics.router)
    app.include_router(admin.router, prefix="/admin")
    app.add_middleware(CORSMiddleware,
                       allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-Tenant-ID", "X-PII-Redaction",
                                      "X-Include-Privacy-Preview"],
                       expose_headers=["X-Request-ID", "X-Inference-Mode"])
    app.add_middleware(GatewayMiddleware, max_bytes=settings.max_request_bytes,
                       max_upload_bytes=settings.max_upload_bytes)
    return app


def app_factory() -> FastAPI:  # uvicorn --factory app.main:app_factory
    return create_app()
