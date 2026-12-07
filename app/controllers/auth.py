from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from app.schemas.auth import RegisterRequest, UserResponse
from app.services import auth as auth_service
from app.utils.responses import SuccessResponse, created_response

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=SuccessResponse[UserResponse],
)
async def register(data: RegisterRequest) -> JSONResponse:
    user = await auth_service.register_user(data)
    return created_response(user, "Account created")
