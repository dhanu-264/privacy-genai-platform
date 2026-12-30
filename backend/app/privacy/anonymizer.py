"""Replace detected PII according to policy, keeping placeholders consistent per request."""
import re
from collections import Counter

from .pii_detector import PIIDetector
from .policies import Policy

PLACEHOLDER = re.compile(r"<([A-Z_]+)_(\d+)>")


class BlockedByPolicy(Exception):
    def __init__(self, entity: str, counts: Counter):
        super().__init__(entity)
        self.entity, self.counts = entity, counts


def mask(entity: str, value: str) -> str:
    if entity == "EMAIL":
        local, _, domain = value.partition("@")
        return f"{local[:1]}***@{domain}"
    if entity in ("PERSON", "ADDRESS"):
        return " ".join(w[:1] + "***" for w in value.split()[:3])
    visible = 4 if len(value) > 6 else 0
    return "X" * (len(value) - visible) + value[len(value) - visible:] if visible else "X" * len(value)


class Anonymizer:
    """One instance per request: the mapping never crosses requests or tenants."""

    def __init__(self, detector: PIIDetector, policy: Policy):
        self.detector, self.policy = detector, policy
        self.mapping: dict[str, str] = {}      # placeholder -> original
        self._reverse: dict[tuple, str] = {}
        self._next: Counter = Counter()
        self.counts: Counter = Counter()

    def redact(self, text: str) -> str:
        # Neutralise caller-supplied placeholder look-alikes so they cannot be "restored".
        text = PLACEHOLDER.sub(lambda m: f"[{m[1]}_{m[2]}]", text)
        detections = self.detector.detect(text, self.policy)
        # A value found once is redacted everywhere, even where context is missing.
        spans = [(d.start, d.end, d.entity) for d in detections]
        seen = {(d.entity, text[d.start:d.end]) for d in detections} | set(self._reverse)
        for entity, value in sorted(seen, key=lambda x: -len(x[1])):
            for m in re.finditer(r"(?<!\w)" + re.escape(value) + r"(?!\w)", text):
                if not any(m.start() < e and s < m.end() for s, e, _ in spans):
                    spans.append((m.start(), m.end(), entity))
        for _, _, entity in spans:
            self.counts[entity] += 1
        for _, _, entity in spans:
            if self.policy.entities[entity].action == "block":
                raise BlockedByPolicy(entity, self.counts)
        out, last = [], 0
        for start, end, entity in sorted(spans):
            value, action = text[start:end], self.policy.entities[entity].action
            out.append(text[last:start])
            if action == "placeholder":
                out.append(self._placeholder(entity, value))
            elif action == "mask":
                out.append(mask(entity, value))
            elif action == "remove":
                out.append(f"[{entity} REMOVED]")
            else:
                out.append(value)
            last = end
        out.append(text[last:])
        return "".join(out)

    def _placeholder(self, entity: str, value: str) -> str:
        key = (entity, value)
        if key not in self._reverse:
            self._next[entity] += 1
            token = f"<{entity}_{self._next[entity]}>"
            self._reverse[key] = token
            self.mapping[token] = value
        return self._reverse[key]
