"""Optional GPU backend (vLLM OpenAI-compatible server)."""
from .model_router import HTTPBackend


class VLLMBackend(HTTPBackend):
    def payload(self, model, messages, params):
        body = super().payload(model, messages, params)
        body.setdefault("max_tokens", 512)
        return body
