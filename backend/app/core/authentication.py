"""Password hashing, API keys and JWTs."""
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from fastapi import Depends, Request
from sqlalchemy import select

from ..config import Settings
from ..database import ApiKey, Tenant, User
from ..errors import APIError

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("timing-equalisation-only")
KEY_PREFIX = "pgw_"


@dataclass(frozen=True)
class Principal:
    kind: str               # api_key | user
    id: str
    tenant_id: str | None   # None = organisation-wide user
    role: str
    application: str

    @property
    def label(self) -> str:
        return f"{self.kind}:{self.id[:12]}"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        ok = _hasher.verify(password_hash or _DUMMY_HASH, password)
    except Argon2Error:
        return False
    return ok and password_hash is not None


def hash_api_key(key: str, settings: Settings) -> str:
    return hmac.new(settings.api_key_pepper.encode(), key.encode(), hashlib.sha256).hexdigest()


def new_api_key(settings: Settings) -> tuple[str, str, str]:
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    return key, key[:10], hash_api_key(key, settings)


def issue_token(user: User, settings: Settings) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": user.id, "iat": now,
                       "exp": now + timedelta(minutes=settings.jwt_ttl_minutes)},
                      settings.jwt_secret, algorithm="HS256")


def _unauthorized() -> APIError:
    return APIError(401, "invalid_api_key", "Missing or invalid credentials")


async def authenticate(request: Request) -> Principal:
    state = request.app.state
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise _unauthorized()
    async with state.db.session() as db:
        if token.startswith(KEY_PREFIX):
            row = (await db.execute(
                select(ApiKey, Tenant).join(Tenant, Tenant.id == ApiKey.tenant_id)
                .where(ApiKey.key_hash == hash_api_key(token, state.settings)))).first()
            if not row:
                raise _unauthorized()
            key, tenant = row
            expires = key.expires_at
            if expires and expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if not key.active or not tenant.active or (expires and expires < datetime.now(timezone.utc)):
                raise _unauthorized()
            return Principal("api_key", key.id, key.tenant_id, "service", key.application)
        try:
            claims = jwt.decode(token, state.settings.jwt_secret, algorithms=["HS256"],
                                options={"require": ["exp", "sub"]})
        except jwt.PyJWTError:
            raise _unauthorized() from None
        # Role and tenant are read from the database, so revocation is immediate.
        user = await db.get(User, claims["sub"])
        if not user or not user.active:
            raise _unauthorized()
        if user.tenant_id:
            tenant = await db.get(Tenant, user.tenant_id)
            if not tenant or not tenant.active:
                raise _unauthorized()
        return Principal("user", user.id, user.tenant_id, user.role, "dashboard")


CurrentPrincipal = Depends(authenticate)
