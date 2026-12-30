from ..database import PrivacyPolicy, RateLimitConfig, Tenant
from ..privacy.policies import Policy


async def create_tenant(session, org_id: str, name: str) -> Tenant:
    tenant = Tenant(org_id=org_id, name=name)
    session.add(tenant)
    await session.flush()
    session.add(RateLimitConfig(tenant_id=tenant.id, allowed_models=[]))
    session.add(PrivacyPolicy(tenant_id=tenant.id, config=Policy().model_dump()))
    return tenant


async def load_policy(session, tenant_id: str) -> Policy:
    row = await session.get(PrivacyPolicy, tenant_id)
    return Policy.model_validate(row.config).validated() if row else Policy()
