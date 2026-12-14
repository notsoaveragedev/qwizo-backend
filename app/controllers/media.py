from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core.deps import CurrentUser
from app.schemas.media import UploadUrlRequest, UploadUrlResponse
from app.services import media as media_service
from app.utils.responses import SuccessResponse, success_response

router = APIRouter(prefix="/media", tags=["media"])


@router.post("/upload-url", response_model=SuccessResponse[UploadUrlResponse])
async def create_upload_url(data: UploadUrlRequest, user: CurrentUser) -> JSONResponse:
    result = await media_service.create_upload_url(user, data.content_type)
    return success_response(result, "Upload the file to upload_url with these fields")
