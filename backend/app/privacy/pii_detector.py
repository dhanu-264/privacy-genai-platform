"""PII detection: Presidio + spaCy NER + custom recognisers, with overlap resolution."""
import logging
import re
from dataclasses import dataclass

from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_analyzer.predefined_recognizers import SpacyRecognizer

from .policies import Policy
from .recognizers import NOT_NAMES, custom_recognizers

LEADING = re.compile(r"(?:(?:customer|applicant|patient|borrower|client|guarantor|dear|mr|mrs|ms|dr|shri|smt)\b\.?\s+)+", re.I)
PRIORITY = {"PAN": 9, "EMAIL": 9, "CARD": 8, "AADHAAR": 7, "MEDICAL_ID": 7, "IFSC": 6,
            "ACCOUNT": 5, "DOB": 6, "PASSPORT": 8, "PHONE": 5, "ADDRESS": 4, "PERSON": 3}


@dataclass(frozen=True)
class Detection:
    entity: str
    start: int
    end: int
    score: float


class PIIDetector:
    def __init__(self, spacy_model: str = "en_core_web_lg"):
        logging.getLogger("presidio-analyzer").setLevel(logging.ERROR)
        import spacy.util
        # Presidio would try to download a missing model; we must never reach the network.
        if not spacy.util.is_package(spacy_model):
            raise RuntimeError(f"spaCy model '{spacy_model}' is not installed")
        nlp = NlpEngineProvider(nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": spacy_model}],
            "ner_model_configuration": {
                "model_to_presidio_entity_mapping": {"PERSON": "PERSON"},
                "labels_to_ignore": ["CARDINAL", "DATE", "MONEY", "ORG", "GPE", "ORDINAL",
                                     "PERCENT", "QUANTITY", "TIME", "NORP", "LAW", "EVENT",
                                     "FAC", "LOC", "PRODUCT", "WORK_OF_ART", "LANGUAGE"],
            },
        }).create_engine()
        registry = RecognizerRegistry(supported_languages=["en"])
        registry.add_recognizer(SpacyRecognizer(supported_entities=["PERSON"]))
        for recognizer in custom_recognizers():
            registry.add_recognizer(recognizer)
        self.engine = AnalyzerEngine(registry=registry, nlp_engine=nlp, supported_languages=["en"])

    def detect(self, text: str, policy: Policy) -> list[Detection]:
        wanted = [e for e, p in policy.entities.items() if p.enabled]
        if not text or not wanted:
            return []
        found = []
        for r in self.engine.analyze(text=text, language="en", entities=wanted):
            start, end = r.start, r.end
            if r.entity_type == "PERSON":
                value = text[start:end].split("\n")[0].rstrip(" .,:;")
                end = start + len(value)
                title = LEADING.match(value)  # NER often swallows "Customer" / "Applicant"
                if title:
                    start, value = start + title.end(), value[title.end():]
                words = value.lower().split()
                if not words or any(w.strip(".:") in NOT_NAMES for w in words) or "<" in value \
                        or any(c.isdigit() for c in value):
                    continue
            if r.score >= policy.entities[r.entity_type].threshold:
                found.append(Detection(r.entity_type, start, end, round(r.score, 2)))
        return resolve_overlaps(found)


def resolve_overlaps(found: list[Detection]) -> list[Detection]:
    """Keep the strongest detection; absorb partial overlaps so nothing leaks at the edges."""
    kept: list[Detection] = []
    for d in sorted(found, key=lambda d: (-d.score, -PRIORITY[d.entity], -(d.end - d.start))):
        clash = [k for k in kept if d.start < k.end and k.start < d.end]
        if not clash:
            kept.append(d)
            continue
        winner = clash[0]
        lo = min([d.start, *(k.start for k in clash)])
        hi = max([d.end, *(k.end for k in clash)])
        kept = [k for k in kept if k not in clash]
        kept.append(Detection(winner.entity, lo, hi, winner.score))
    return sorted(kept, key=lambda d: d.start)
