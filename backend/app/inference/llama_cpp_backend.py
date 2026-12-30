"""llama.cpp (llama-server) backend serving GGUF models over its OpenAI-compatible API."""
from .model_router import HTTPBackend


class LlamaCppBackend(HTTPBackend):
    pass  # llama-server speaks the shared protocol unchanged
