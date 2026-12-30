"""Seeding of registry entries from the environment."""
from sqlalchemy import select

from ..config import Settings
from ..database import ModelEntry


async def seed_models(session, settings: Settings) -> None:
    existing = {m.name for m in (await session.execute(select(ModelEntry))).scalars()}
    wanted = []
    if settings.llama_cpp_url:
        wanted.append(ModelEntry(name=settings.llama_cpp_model_name, backend="llama_cpp",
                                 endpoint=settings.llama_cpp_url, model_format="GGUF"))
    if settings.vllm_url and settings.vllm_model_name:
        wanted.append(ModelEntry(name=settings.vllm_model_name, backend="vllm",
                                 endpoint=settings.vllm_url, model_format="safetensors",
                                 upstream_name=settings.vllm_model_name))
    if settings.demo_mode:
        wanted.append(ModelEntry(name="demo-simulator", backend="demo", family="simulator",
                                 parameter_count="0", quantization="none", model_format="none",
                                 status="available"))
    new = [m for m in wanted if m.name not in existing]
    if new and not existing:
        new[0].is_default = True
    session.add_all(new)
