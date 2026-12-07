from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from app.core.deps import CurrentUser
from app.schemas.auth import LoginRequest, LoginResponse, RegisterRequest, UserResponse
from app.services import auth as auth_service
from app.utils.responses import SuccessResponse, created_response, success_response

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=SuccessResponse[UserResponse],
)
async def register(data: RegisterRequest) -> JSONResponse:
    user = await auth_service.register_user(data)
    return created_response(
        user, "Account created successfully. Please verify your email to activate your account."
    )

@router.post("/login", response_model=SuccessResponse[LoginResponse])
async def login(data: LoginRequest) -> JSONResponse:
    result = await auth_service.login_user(data)
    return success_response(result, "User logged in successfully")

@router.get("/me", response_model=SuccessResponse[UserResponse])
async def me(user: CurrentUser) -> JSONResponse:
    return success_response(auth_service.user_response(user))
