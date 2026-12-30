"""Stage timings for the request-trace UI, mirrored into OpenTelemetry spans."""
import time
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

tracer = trace.get_tracer("privacy-gateway")
_configured = False


def configure_tracing(otlp_endpoint: str) -> None:
    global _configured
    if _configured or not otlp_endpoint:
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    provider = TracerProvider(resource=Resource.create({"service.name": "privacy-gateway"}))
    provider.add_span_processor(BatchSpanProcessor(
        OTLPSpanExporter(endpoint=otlp_endpoint.rstrip("/") + "/v1/traces")))
    trace.set_tracer_provider(provider)
    _configured = True


class Timer:
    def __init__(self, request_id: str):
        self.request_id, self.start = request_id, time.perf_counter()
        self.stages: dict[str, float] = {}

    @contextmanager
    def stage(self, name: str):
        began = time.perf_counter()
        # record_exception=False: exception messages could quote user input.
        with tracer.start_as_current_span(name, record_exception=False,
                                          set_status_on_exception=False) as span:
            span.set_attribute("gateway.request_id", self.request_id)
            try:
                yield
            finally:
                self.stages[name] = round(
                    self.stages.get(name, 0) + (time.perf_counter() - began) * 1000, 2)

    @property
    def total_ms(self) -> float:
        return round((time.perf_counter() - self.start) * 1000, 2)
