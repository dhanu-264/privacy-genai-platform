"""Role-based access control and tenant scoping. All checks are server side."""
from fastapi import Depends

from ..errors import APIError
from .authentication import Principal, authenticate

ROLES = ("platform_admin", "tenant_admin", "auditor", "developer")

PERMISSIONS = {
    "platform_admin": {"inference", "dashboard:read", "audit:read", "keys:manage", "policy:manage",
                       "users:manage", "models:manage", "tenants:manage", "settings:manage"},
    "tenant_admin": {"inference", "dashboard:read", "audit:read", "keys:manage", "policy:manage",
                     "users:manage"},
    "auditor": {"dashboard:read", "audit:read"},
    "developer": {"inference", "dashboard:read"},
    "service": {"inference"},  # API keys can never call management endpoints
}


def require(permission: str):
    async def dependency(principal: Principal = Depends(authenticate)) -> Principal:
        if permission not in PERMISSIONS.get(principal.role, set()):
            raise APIError(403, "forbidden", "Your role does not permit this action")
        return principal
    return Depends(dependency)


def scope(principal: Principal, requested: str | None = None) -> str | None:
    """Tenant filter to apply. Tenant-bound principals can never widen it."""
    if principal.tenant_id:
        if requested and requested != principal.tenant_id:
            raise APIError(404, "not_found", "Resource not found")
        return principal.tenant_id
    return requested
