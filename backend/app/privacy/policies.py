"""Tenant-configurable privacy policy."""
from typing import Literal

from pydantic import BaseModel, Field

ENTITIES = ["PERSON", "EMAIL", "PHONE", "PAN", "AADHAAR", "ACCOUNT", "CARD", "ADDRESS",
            "MEDICAL_ID", "IFSC",
            "DOB", "PASSPORT"]

Action = Literal["placeholder", "mask", "remove", "block", "allow"]


class EntityPolicy(BaseModel):
    enabled: bool = True
    action: Action = "placeholder"
    threshold: float = Field(0.4, ge=0, le=1)
    restore: bool = True  # may the original value be put back into the response?


def _defaults() -> dict[str, EntityPolicy]:
    policies = {name: EntityPolicy() for name in ENTITIES}
    for name in ("CARD", "AADHAAR"):
        policies[name] = EntityPolicy(restore=False)
    policies["PERSON"] = EntityPolicy(threshold=0.5)
    return policies


class Policy(BaseModel):
    entities: dict[str, EntityPolicy] = Field(default_factory=_defaults)
    output_inspection: Literal["redact", "block", "flag", "off"] = "redact"
    restore_placeholders: bool = True
    allow_client_disable: bool = False  # may a caller switch redaction off per request?

    def validated(self) -> "Policy":
        unknown = set(self.entities) - set(ENTITIES)
        if unknown:
            raise ValueError("unknown entity type")
        merged = _defaults()
        merged.update(self.entities)
        return self.model_copy(update={"entities": merged})
