"""Prometheus metrics. Labels are deliberately low-cardinality and contain no user data."""
import psutil
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

REGISTRY = CollectorRegistry()
BUCKETS = (.01, .05, .1, .25, .5, 1, 2.5, 5, 10, 30, 60, 120)
REQUESTS = Counter("gateway_requests_total", "Requests", ["model", "status"], registry=REGISTRY)
LATENCY = Histogram("gateway_request_seconds", "Total latency", ["model"], buckets=BUCKETS, registry=REGISTRY)
INFERENCE = Histogram("gateway_inference_seconds", "Inference latency", ["model"], buckets=BUCKETS, registry=REGISTRY)
TTFT = Histogram("gateway_ttft_seconds", "Time to first token", ["model"], buckets=BUCKETS, registry=REGISTRY)
TOKENS = Counter("gateway_tokens_total", "Tokens", ["model", "kind"], registry=REGISTRY)
PII = Counter("gateway_pii_detections_total", "PII detections", ["entity", "stage"], registry=REGISTRY)
INFLIGHT = Gauge("gateway_inflight_requests", "Concurrent inference requests", registry=REGISTRY)
CPU = Gauge("gateway_host_cpu_percent", "CPU utilisation", registry=REGISTRY)
MEM = Gauge("gateway_host_memory_percent", "Memory utilisation", registry=REGISTRY)
CPU.set_function(lambda: psutil.cpu_percent())
MEM.set_function(lambda: psutil.virtual_memory().percent)


def gpu_stats() -> list[dict] | None:
    """NVIDIA only, and only if NVML is visible to the gateway process."""
    try:
        import pynvml
        pynvml.nvmlInit()
        out = []
        for i in range(pynvml.nvmlDeviceGetCount()):
            h = pynvml.nvmlDeviceGetHandleByIndex(i)
            mem = pynvml.nvmlDeviceGetMemoryInfo(h)
            out.append({"utilization_percent": pynvml.nvmlDeviceGetUtilizationRates(h).gpu,
                        "memory_used_mb": mem.used // 2**20, "memory_total_mb": mem.total // 2**20})
        return out
    except Exception:
        return None


def system_stats() -> dict:
    mem = psutil.virtual_memory()
    return {"cpu_percent": psutil.cpu_percent(), "memory_percent": mem.percent,
            "memory_used_mb": (mem.total - mem.available) // 2**20,
            "memory_total_mb": mem.total // 2**20, "gpu": gpu_stats(),
            "scope": "gateway host/container, not the inference server"}
