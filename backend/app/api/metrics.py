import hmac

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from ..errors import APIError
from ..observability.metrics import REGISTRY

router = APIRouter(tags=["metrics"])


@router.get("/metrics")
async def metrics(request: Request):
    token = request.app.state.settings.metrics_token
    supplied = request.headers.get("authorization", "")
    if token and not hmac.compare_digest(supplied, f"Bearer {token}"):
        raise APIError(401, "unauthorized", "Metrics token required")
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)
