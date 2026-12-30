"""Custom regex recognisers (India-centric banking/health identifiers) for Presidio."""
import re
from dataclasses import dataclass

from presidio_analyzer import Pattern, PatternRecognizer

# Verhoeff tables (Aadhaar check digit)
_D = [[0,1,2,3,4,5,6,7,8,9],[1,2,3,4,0,6,7,8,9,5],[2,3,4,0,1,7,8,9,5,6],[3,4,0,1,2,8,9,5,6,7],
      [4,0,1,2,3,9,5,6,7,8],[5,9,8,7,6,0,4,3,2,1],[6,5,9,8,7,1,0,4,3,2],[7,6,5,9,8,2,1,0,4,3],
      [8,7,6,5,9,3,2,1,0,4],[9,8,7,6,5,4,3,2,1,0]]
_P = [[0,1,2,3,4,5,6,7,8,9],[1,5,7,6,2,8,3,0,9,4],[5,8,0,3,7,9,6,1,4,2],[8,9,1,6,0,4,3,5,2,7],
      [9,4,5,3,1,2,6,8,7,0],[4,2,8,6,5,7,3,9,0,1],[2,7,9,3,8,0,6,4,1,5],[7,0,4,6,9,1,3,2,5,8]]


def verhoeff_valid(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def luhn_valid(number: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(number)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


@dataclass(frozen=True)
class Spec:
    entity: str
    regex: str
    score: float
    group: int = 0           # capture group holding the sensitive value
    flags: int = re.IGNORECASE


_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DATE = (r"(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}(?:st|nd|rd|th)?[ \t]+"
         + _MONTH + r",?[ \t]+\d{4}|" + _MONTH + r"[ \t]+\d{1,2},?[ \t]+\d{4})")
_NAME = r"[A-Z][a-z'\-]+(?:[ \t]+[A-Z][a-z'\-]*\.?){0,3}"

SPECS = [
    Spec("EMAIL", r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b", 0.95),
    Spec("PAN", r"\b[A-Z]{5}[0-9]{4}[A-Z]\b", 0.95),
    Spec("AADHAAR", r"(?<![\d-])[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?![\d-])", 0.6),
    Spec("CARD", r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])", 0.6),
    Spec("PHONE", r"(?<![\w-])(?:\+91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?![\w-])", 0.75),
    Spec("PHONE", r"(?<![\w-])\+\d{1,3}[ -]?\(?\d{2,4}\)?[ -]?\d{3,4}[ -]?\d{3,4}(?![\w-])", 0.7),
    Spec("ACCOUNT", r"(?:\baccount|\ba/c|\bacct)\b\.?(?:[ \t]*(?:number|no\.?|#))?[ \t]*(?:is[ \t]+)?[:#-]?[ \t]*(\d{9,18})\b", 0.97, 1),
    Spec("ACCOUNT", r"(?<![\d-])\d{9,18}(?![\d-])", 0.45),
    Spec("IFSC", r"\b[A-Z]{4}0[A-Z0-9]{6}\b", 0.85, flags=0),
    Spec("MEDICAL_ID", r"\b(?:MRN|UHID|ABHA|patient[ \t]+id|medical[ \t]+record(?:[ \t]+(?:number|no\.?))?|insurance[ \t]+member[ \t]+id|policy[ \t]+(?:number|no\.?))[ \t]*[:#-]?[ \t]*([A-Z0-9][A-Z0-9-]{3,19}\d[A-Z0-9-]{0,6})\b", 0.9, 1),
    Spec("ADDRESS", r"(?:\baddress|\bresiding[ \t]+at|\bresides[ \t]+at)[ \t]*[:-]?[ \t]+([^\n;]{8,160}?\b\d{3}[ ]?\d{3}\b)", 0.9, 1),
    Spec("ADDRESS", r"\baddress[ \t]*:[ \t]*([^\n;]{8,160}[^\n;.\s])", 0.8, 1),
    Spec("ADDRESS", r"\b(?:flat|house|plot|door)[ \t]*(?:no\.?)?[ \t]*[\w/-]*\d[\w/-]*,[^\n;]{6,120}?\b\d{3}[ ]?\d{3}\b", 0.85),
    Spec("ADDRESS", r"\b(?:lives|living|resides|residing|staying)[ \t]+at[ \t]+(\d+[A-Za-z]?,?[ \t]+[^\n;.]{3,100}?\b(?:street|road|nagar|colony|lane|avenue|marg|layout)\b(?:,[ \t]*[A-Z][a-z]+)*)", 0.8, 1),
    Spec("DOB", r"(?:\bdob\b|\bd\.o\.b\.?|\bdate[ \t]+of[ \t]+birth|\bborn(?:[ \t]+on)?\b)[ \t]*(?:is[ \t]+)?[:-]?[ \t]*(" + _DATE + r")", 0.9, 1),
    Spec("PASSPORT", r"\bpassport(?:[ \t]*(?:number|no\.?|#))?[ \t]*(?:is[ \t]+)?[:#-]?[ \t]*([A-Z][ -]?\d{7})\b", 0.95, 1),
    Spec("ACCOUNT", r"(?:\baccount|\ba/c|\bacct)\b\.?(?:[ \t]*(?:number|no\.?))?[ \t]+(?:ending(?:[ \t]+(?:in|with))?[ \t]+)(\d{3,6})\b", 0.9, 1),
    Spec("ACCOUNT", r"(?:\baccount|\ba/c|\bacct)\b\.?[ \t]*[:#-]?[ \t]*([X*]{2,}[ -]?\d{3,6})\b", 0.9, 1),
    Spec("CARD", r"\bcard\b(?:[ \t]*(?:number|no\.?))?[ \t]+ending(?:[ \t]+(?:in|with))?[ \t]+(\d{4})\b", 0.9, 1),
    Spec("EMAIL", r"\b[\w.+-]+[ \t]*(?:\[at\]|\(at\)|[ \t]at[ \t](?!(?:the|a|an)\b))[ \t]*[\w-]+(?:[ \t]*(?:\[dot\]|\(dot\)|[ \t]dot[ \t])[ \t]*[\w-]+)*[ \t]*(?:\[dot\]|\(dot\)|[ \t]dot[ \t])[ \t]*(?:com|org|net|in|co|io|edu|gov)\b", 0.85),
    Spec("PHONE", r"(?<![\w-])0\d{2,4}[ -]\d{3,4}[ -]?\d{4}(?![\w-])", 0.7),
    Spec("ADDRESS", r"\b[A-Z]{1,2}-\d{1,4},[ \t]*(?:Sector|Block|Phase)[ \t-]*\w{1,4}(?:,[ \t]*[A-Z][a-z]+)*", 0.8),
    # Contextual names back up the statistical NER model, which misses many Indian names.
    Spec("PERSON", r"(?i:\b(?:customer|applicant|patient|borrower|client|guarantor|co-applicant)(?:[ \t]+name)?[ \t]*(?::|is\b)?|\bname[ \t]*:|\b(?:mr|mrs|ms|dr|shri|smt)\.?)[ \t]+(" + _NAME + r")", 0.85, 1, 0),
]

# Capitalised words that follow "Customer"/"Applicant" but are not names.
NOT_NAMES = {"salary", "loan", "bank", "email", "phone", "pan", "aadhaar", "address", "savings",
             "employer", "income", "designation", "overview", "name", "details", "information", "profile", "service", "services", "id",
             "number", "account", "type", "the", "is", "has", "was", "summary", "data", "care",
             "support", "relationship", "declaration", "signature", "consent", "record", "history"}


class SpecRecognizer(PatternRecognizer):
    """Presidio recogniser that supports capture groups and checksum validation."""

    def __init__(self, spec: Spec, index: int):
        super().__init__(supported_entity=spec.entity, name=f"{spec.entity}_{index}",
                         patterns=[Pattern(spec.entity, spec.regex, spec.score)])
        self.spec = spec
        self.compiled = re.compile(spec.regex, spec.flags)

    def analyze(self, text, entities, nlp_artifacts=None, regex_flags=None):
        from presidio_analyzer import RecognizerResult
        results = []
        for m in self.compiled.finditer(text):
            start, end = m.span(self.spec.group)
            value, score = text[start:end], self.spec.score
            digits = re.sub(r"\D", "", value)
            if self.spec.entity == "CARD" and not self.spec.group:  # group = "ending 1234" form
                if not (13 <= len(digits) <= 19):
                    continue
                score = 0.95 if luhn_valid(digits) else 0.4
            elif self.spec.entity == "AADHAAR":
                # A failed checksum is still redacted by default: a typo is still sensitive.
                score = 0.95 if verhoeff_valid(digits) else 0.6
            elif self.spec.entity == "PERSON" and value.split()[0].lower() in NOT_NAMES:
                continue
            results.append(RecognizerResult(self.spec.entity, start, end, score))
        return results


def custom_recognizers() -> list[PatternRecognizer]:
    return [SpecRecognizer(spec, i) for i, spec in enumerate(SPECS)]
