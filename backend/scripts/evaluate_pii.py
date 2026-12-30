#!/usr/bin/env python3
"""Measure PII recall and false positives on a labelled JSONL file.

  python scripts/evaluate_pii.py [--data file.jsonl] [--model en_core_web_lg] [--show-misses]
Each line: {"text": "...", "pii": [["PERSON", "exact value"], ...]}. Use your own data for real numbers.
A value counts as caught only if every one of its characters is redacted.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.privacy.pii_detector import PIIDetector  # noqa: E402
from app.privacy.policies import Policy  # noqa: E402


def evaluate(path, model):
    detector, policy = PIIDetector(model), Policy()
    total, caught, misses, false_positives = Counter(), Counter(), [], []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        found = detector.detect(row["text"], policy)
        covered = {i for d in found for i in range(d.start, d.end)}
        labelled = set()
        for entity, value in row["pii"]:
            start = row["text"].index(value)
            span = set(range(start, start + len(value)))
            labelled |= span
            total[entity] += 1
            if span <= covered:
                caught[entity] += 1
            else:
                misses.append((entity, row["text"]))
        false_positives += [(d.entity, row["text"]) for d in found
                            if not labelled & set(range(d.start, d.end))]
    return total, caught, misses, false_positives


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=Path(__file__).with_name("pii_eval.jsonl"))
    ap.add_argument("--model", default="en_core_web_lg")
    ap.add_argument("--show-misses", action="store_true")
    args = ap.parse_args()
    total, caught, misses, fps = evaluate(args.data, args.model)
    for entity in sorted(total):
        print(f"{entity:11} {caught[entity]}/{total[entity]}")
    print(f"recall {sum(caught.values())}/{sum(total.values())}   false positives {len(fps)}   model {args.model}")
    if args.show_misses:
        for kind, rows in (("MISS", misses), ("FALSE+", fps)):
            for entity, text in rows:
                print(f"  {kind} {entity}: {text}")


if __name__ == "__main__":
    main()
