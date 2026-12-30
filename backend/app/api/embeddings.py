from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..errors import APIError
from ..schemas.chat import EmbeddingRequest
from ..services.pipeline import estimate_tokens, execute

router = APIRouter(tags=["inference"])


@router.post("/v1/embeddings")
async def embeddings(request: Request):
    async def handler(run):
        body = await run.admit(EmbeddingRequest)
        inputs = [body.input] if isinstance(body.input, str) else body.input
        if not inputs or len(inputs) > 128:
            raise APIError(400, "invalid_request", "Provide between 1 and 128 inputs")
        safe = run.redact(inputs)
        model = await run.route(body.model)
        if not model.supports_embeddings or model.backend == "demo":
            raise APIError(400, "embeddings_not_supported", "This model backend does not provide embeddings")
        with run.timer.stage("model_inference"):
            result = await run.state.router.backend(model).embed(model, safe)
        tokens = (result.get("usage") or {}).get("prompt_tokens") or estimate_tokens("".join(safe))
        run.record.prompt_tokens = run.used_tokens = tokens
        run.record.inference_ms = run.timer.stages["model_inference"]
        return JSONResponse({"object": "list", "model": model.name, "data": result.get("data", []),
                             "usage": {"prompt_tokens": tokens, "total_tokens": tokens}})
    return await execute(request, "embeddings", handler)
