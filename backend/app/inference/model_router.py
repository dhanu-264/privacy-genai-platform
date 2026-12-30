"""Backend interface, private-endpoint enforcement and model routing."""
import asyncio
import ipaddress
import json
import socket
from dataclasses import dataclass
from typing import AsyncIterator
from urllib.parse import urlparse

import httpx
from sqlalchemy import select

from ..database import ModelEntry, now
from ..errors import APIError


@dataclass
class Chunk:
    text: str = ""
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


async def assert_private_endpoint(url: str, extra_hosts: set[str]) -> None:
    """Sensitive data may only reach loopback/private addresses (re-checked on each call)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username:
        raise APIError(400, "invalid_endpoint", "Endpoint must be a plain http(s) URL")
    host = parsed.hostname
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise APIError(503, "backend_unavailable", "Inference host cannot be resolved") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        private = (ip.is_private or ip.is_loopback) and not ip.is_link_local and not ip.is_unspecified
        if not private and host not in extra_hosts:
            raise APIError(400, "external_endpoint_forbidden",
                           "Public inference endpoints are not permitted")


class HTTPBackend:
    """Shared client for OpenAI-compatible local servers (llama-server, vLLM)."""

    def __init__(self, extra_hosts: set[str], timeout: float, transport=None):
        self.extra_hosts = extra_hosts
        # trust_env=False: never route prompts through an HTTP(S)_PROXY.
        self.client = httpx.AsyncClient(timeout=timeout, trust_env=False,
                                        follow_redirects=False, transport=transport)

    def _url(self, model: ModelEntry, path: str) -> str:
        return model.endpoint.rstrip("/").removesuffix("/v1") + path

    def payload(self, model: ModelEntry, messages: list[dict], params: dict) -> dict:
        return {"model": model.upstream_name or model.name, "messages": messages,
                "stream": True, "stream_options": {"include_usage": True}, **params}

    async def stream(self, model, messages, params) -> AsyncIterator[Chunk]:
        await assert_private_endpoint(model.endpoint, self.extra_hosts)
        try:
            async with self.client.stream("POST", self._url(model, "/v1/chat/completions"),
                                          json=self.payload(model, messages, params)) as response:
                if response.status_code != 200:
                    raise APIError(502, "backend_error", "Inference server returned an error")
                finished = False
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        finished = True
                        break
                    event = json.loads(data)
                    if "error" in event:
                        raise APIError(502, "backend_error", "Inference server returned an error")
                    usage = event.get("usage") or {}
                    for choice in event.get("choices") or [{}]:
                        yield Chunk((choice.get("delta") or {}).get("content") or "",
                                    choice.get("finish_reason"),
                                    usage.get("prompt_tokens"), usage.get("completion_tokens"))
                        finished = finished or bool(choice.get("finish_reason"))
                if not finished:
                    raise APIError(502, "backend_error", "Inference stream ended unexpectedly")
        except httpx.TimeoutException:
            raise APIError(504, "backend_timeout", "Inference timed out") from None
        except (httpx.HTTPError, json.JSONDecodeError):
            raise APIError(503, "backend_unavailable", "Inference server is unavailable") from None

    async def embed(self, model, inputs: list[str]) -> dict:
        await assert_private_endpoint(model.endpoint, self.extra_hosts)
        try:
            r = await self.client.post(self._url(model, "/v1/embeddings"),
                                       json={"model": model.upstream_name or model.name, "input": inputs})
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError):
            raise APIError(503, "backend_unavailable", "Embedding backend is unavailable") from None

    async def health(self, model) -> bool:
        try:
            await assert_private_endpoint(model.endpoint, self.extra_hosts)
            for path in ("/health", "/v1/models"):
                if (await self.client.get(self._url(model, path), timeout=5)).status_code == 200:
                    return True
        except (httpx.HTTPError, APIError):
            pass
        return False


class ModelRouter:
    def __init__(self, backends: dict):
        self.backends = backends

    async def resolve(self, session, requested: str, allowed: list[str]) -> ModelEntry:
        query = select(ModelEntry).where(ModelEntry.enabled.is_(True))
        models = {m.name: m for m in (await session.execute(query)).scalars()
                  if m.backend in self.backends and (not allowed or m.name in allowed)}
        if requested in ("default", "local-model") and requested not in models:
            chosen = next((m for m in models.values() if m.is_default), None)
        else:
            chosen = models.get(requested)
        if not chosen:
            # Same answer for unknown, disabled and forbidden models.
            raise APIError(404, "model_not_found", "Model is not available to this tenant")
        return chosen

    def backend(self, model: ModelEntry):
        return self.backends[model.backend]

    async def check(self, model: ModelEntry) -> bool:
        ok = model.backend in self.backends and await self.backend(model).health(model)
        model.status, model.last_checked = ("available" if ok else "unavailable"), now()
        return ok
