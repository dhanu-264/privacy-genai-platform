"""Encrypted, short-lived placeholder vault and controlled restoration."""
import json

from cryptography.fernet import Fernet

from .anonymizer import PLACEHOLDER
from .policies import Policy


class PlaceholderVault:
    """Mappings live in Redis, encrypted, under tenant+request scoped keys with a TTL."""

    def __init__(self, redis, key: str, ttl: int):
        self.redis, self.ttl = redis, ttl
        self.fernet = Fernet(key.encode() if key else Fernet.generate_key())

    @staticmethod
    def _key(tenant_id: str, request_id: str) -> str:
        return f"vault:{tenant_id}:{request_id}"

    async def put(self, tenant_id: str, request_id: str, mapping: dict[str, str]) -> None:
        if mapping:
            blob = self.fernet.encrypt(json.dumps(mapping).encode())
            await self.redis.set(self._key(tenant_id, request_id), blob, ex=self.ttl)

    async def get(self, tenant_id: str, request_id: str) -> dict[str, str]:
        blob = await self.redis.get(self._key(tenant_id, request_id))
        return json.loads(self.fernet.decrypt(blob)) if blob else {}

    async def delete(self, tenant_id: str, request_id: str) -> None:
        await self.redis.delete(self._key(tenant_id, request_id))


def restore(text: str, mapping: dict[str, str], policy: Policy) -> str:
    if not policy.restore_placeholders:
        return text

    def replace(m):
        rule = policy.entities.get(m[1])
        if rule and rule.restore and m[0] in mapping:
            return mapping[m[0]]
        return m[0]

    return PLACEHOLDER.sub(replace, text)
