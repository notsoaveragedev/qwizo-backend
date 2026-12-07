from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.db import ping_mongo
from app.utils.responses import success_response, error_response

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> JSONResponse:
    return success_response({"env": get_settings().env}, "Service is running")


@router.get("/ready")
async def ready() -> JSONResponse:
    checks = {"mongo": "ok" if await ping_mongo() else "down"}
    if "down" in checks.values():
        return error_response(
            status.HTTP_503_SERVICE_UNAVAILABLE, "SERVICE_UNAVAILABLE", "Not ready", checks
        )
    return success_response(checks, "Ready")
