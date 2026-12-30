"""Append-only, HMAC-chained audit log. Tampering or deletion breaks the chain."""
import asyncio
import hashlib
import hmac
import json

from sqlalchemy import select, text

from ..database import AuditEvent, Database, now

GENESIS = "0" * 64
_FIELDS = ("ts", "tenant_id", "actor", "category", "action", "target", "details", "prev_hash")


class AuditLog:
    def __init__(self, db: Database, key: str):
        self.db, self.key = db, key.encode()
        self._lock = asyncio.Lock()

    def _mac(self, event: dict) -> str:
        payload = json.dumps({f: event[f] for f in _FIELDS}, sort_keys=True, separators=(",", ":"))
        return hmac.new(self.key, payload.encode(), hashlib.sha256).hexdigest()

    async def record(self, *, actor: str, category: str, action: str, target: str = "",
                     tenant_id: str | None = None, details: dict | None = None) -> None:
        """Callers pass identifiers, counts and codes only - never free text from users."""
        async with self._lock, self.db.session() as s, s.begin():
            if s.bind.dialect.name == "postgresql":  # serialise the chain across processes
                await s.execute(text("SELECT pg_advisory_xact_lock(727274)"))
            previous = (await s.execute(
                select(AuditEvent.hash).order_by(AuditEvent.seq.desc()).limit(1))).scalar()
            event = {"ts": now().isoformat(), "tenant_id": tenant_id, "actor": actor,
                     "category": category, "action": action, "target": target,
                     "details": details or {}, "prev_hash": previous or GENESIS}
            s.add(AuditEvent(**event, hash=self._mac(event)))

    async def verify(self) -> dict:
        previous, count = GENESIS, 0
        async with self.db.session() as s:
            result = await s.stream_scalars(select(AuditEvent).order_by(AuditEvent.seq))
            async for row in result:
                event = {f: getattr(row, f) for f in _FIELDS}
                if row.prev_hash != previous or not hmac.compare_digest(row.hash, self._mac(event)):
                    return {"valid": False, "checked": count, "first_bad_seq": row.seq}
                previous, count = row.hash, count + 1
        # Removing the newest rows cannot be seen from the chain alone; anchor head_hash externally.
        return {"valid": True, "checked": count, "head_hash": previous}
