#!/usr/bin/env python3
"""Compare FP16 / INT8 / INT4 builds of one model on a fixed evaluation set.

Run one llama-server (or vLLM) per precision, then:
  python scripts/benchmark.py --name my-model \
      --target FP16=http://127.0.0.1:8081,/models/m-f16.gguf,12345 \
      --target INT4=http://127.0.0.1:8083,/models/m-q4.gguf,12347
Each target is URL[,model_file[,server_pid]]. File gives size; PID gives resident memory.
Add --upload http://localhost:8000 with GATEWAY_TOKEN set to show results in the dashboard.
"""
import argparse
import hashlib
import json
import math
import os
import platform
import statistics
import sys
import time
from pathlib import Path

import httpx
import psutil

DATASET = Path(__file__).with_name("eval_dataset.jsonl")


def run_prompt(client, url, prompt, max_tokens):
    began = time.perf_counter()
    first, pieces, tokens = None, [], None
    body = {"model": "bench", "messages": [{"role": "user", "content": prompt}], "stream": True,
            "temperature": 0, "seed": 1, "max_tokens": max_tokens,
            "stream_options": {"include_usage": True}}
    with client.stream("POST", url.rstrip("/") + "/v1/chat/completions", json=body) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                continue
            event = json.loads(line[5:])
            tokens = (event.get("usage") or {}).get("completion_tokens") or tokens
            for choice in event.get("choices") or []:
                piece = choice.get("delta", {}).get("content")
                if piece:
                    first = first or time.perf_counter()
                    pieces.append(piece)
    end = time.perf_counter()
    text = "".join(pieces)
    count = tokens or len(pieces)  # one stream chunk per token when usage is absent
    return {"ttft_ms": (first - began) * 1000 if first else None, "latency_ms": (end - began) * 1000,
            "tps": count / (end - first) if first and end > first else None, "text": text}


def quality(text, keywords):
    """Fraction of expected facts present: a coarse proxy, not a substitute for human review."""
    return sum(k.lower() in text.lower() for k in keywords) / len(keywords)


def mean(values):
    values = [v for v in values if v is not None]
    return round(statistics.mean(values), 2) if values else None


def benchmark(url, model_file, pid, rows, repeats, max_tokens):
    peak = 0
    with httpx.Client(timeout=600, trust_env=False) as client:
        run_prompt(client, url, "warm up", 4)
        results = []
        for _ in range(repeats):
            for row in rows:
                result = run_prompt(client, url, row["prompt"], max_tokens)
                result["quality"] = quality(result["text"], row["expected"])
                results.append(result)
                if pid:
                    peak = max(peak, psutil.Process(pid).memory_info().rss)
    latencies = sorted(r["latency_ms"] for r in results)
    return {"model_size_mb": round(os.path.getsize(model_file) / 2**20, 2) if model_file else None,
            "memory_rss_mb": round(peak / 2**20, 1) if peak else None,
            "ttft_ms": mean(r["ttft_ms"] for r in results),
            "tokens_per_second": mean(r["tps"] for r in results),
            "latency_avg_ms": mean(latencies),
            "latency_p95_ms": round(latencies[math.ceil(0.95 * len(latencies)) - 1], 2),
            "quality_score": mean(r["quality"] for r in results), "samples": len(results)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", required=True)
    ap.add_argument("--target", action="append", required=True, help="FP16|INT8|INT4=URL[,file[,pid]]")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--max-tokens", type=int, default=128)
    ap.add_argument("--out", default="benchmark_results.json")
    ap.add_argument("--upload", help="gateway base URL")
    args = ap.parse_args()
    raw = DATASET.read_bytes()
    rows = [json.loads(line) for line in raw.decode().splitlines() if line.strip()]
    hardware = f"{platform.machine()}, {psutil.cpu_count()} CPUs, {psutil.virtual_memory().total // 2**30} GB RAM"
    output = []
    for spec in args.target:
        precision, _, rest = spec.partition("=")
        if precision not in ("FP16", "INT8", "INT4"):
            sys.exit(f"precision must be FP16, INT8 or INT4, not {precision}")
        url, model_file, pid = (rest.split(",") + [None, None])[:3]
        print(f"benchmarking {precision} at {url} ...", file=sys.stderr)
        result = {"model_name": args.name, "precision": precision, "hardware": hardware,
                  "dataset_hash": hashlib.sha256(raw).hexdigest(),
                  "metrics": benchmark(url, model_file, int(pid) if pid else None, rows,
                                       args.repeats, args.max_tokens)}
        output.append(result)
        if args.upload:
            r = httpx.post(args.upload.rstrip("/") + "/admin/benchmarks", json=result,
                           headers={"Authorization": f"Bearer {os.environ['GATEWAY_TOKEN']}"})
            r.raise_for_status()
    Path(args.out).write_text(json.dumps(output, indent=2))
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
