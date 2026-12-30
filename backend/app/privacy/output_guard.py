"""Inspect model output (still in placeholder form) before anything is restored."""
import re
from collections import Counter

from .pii_detector import PIIDetector
from .policies import Policy

DECISION = re.compile(
    r"[^.\n]*\b(?:(?:loan|application|credit)\b[^.\n]{0,40}\b(?:is|should be|has been|can be|must be)\s+"
    r"(?:approved|rejected|declined|sanctioned)|(?:i|we)\s+(?:recommend|suggest)\s+(?:approval|approving|rejection|rejecting|declining)|"
    r"recommendation\s*:\s*(?:approve|reject|decline))\b[^.\n]*\.?", re.IGNORECASE)


class OutputBlocked(Exception):
    def __init__(self, counts: Counter):
        super().__init__("output blocked")
        self.counts = counts


def inspect_output(text: str, detector: PIIDetector, policy: Policy) -> tuple[str, Counter]:
    """Find PII the model produced itself. Placeholders are left untouched."""
    counts: Counter = Counter()
    if policy.output_inspection == "off":
        return text, counts
    found = [d for d in detector.detect(text, policy)
             if policy.entities[d.entity].action != "allow"
             and not re.fullmatch(r"\W*<[A-Z_]+_\d+>\W*", text[d.start:d.end])]
    for d in found:
        counts[d.entity] += 1
    if not found or policy.output_inspection == "flag":
        return text, counts
    if policy.output_inspection == "block":
        raise OutputBlocked(counts)
    for d in reversed(found):
        text = text[:d.start] + f"[{d.entity} WITHHELD]" + text[d.end:]
    return text, counts


def strip_credit_decisions(text: str) -> tuple[str, bool]:
    cleaned, n = DECISION.subn(" [Credit decision statement removed: human review required.]", text)
    return cleaned, n > 0
