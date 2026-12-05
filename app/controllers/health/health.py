from fastapi import APIRouter
from fastapi.responses import JSONResponse
from app.utils.responses import succcess_response


router = APIRouter(tags=["health"])

@router.get("/health")
async def health() -> JSONResponse:
    return succcess_response({"status": "ok"})