from typing import Annotated

from fastapi import APIRouter, Cookie, status
from fastapi.responses import JSONResponse

from app.core.deps import CurrentAuth, CurrentUser, Device
from app.schemas.auth import (
    ChangePasswordRequest,
    EmailRequest,
    LoginRequest,
    LoginResponse,
    RegisterRequest,
    ResetPasswordRequest,
    SessionResponse,
    TokenResponse,
    UserResponse,
    VerifyEmailRequest,
)
from app.services import auth as auth_service
from app.services import sessions as session_service
from app.utils.cookies import REFRESH_COOKIE, clear_refresh_cookie, set_refresh_cookie
from app.utils.ids import parse_object_id
from app.utils.responses import SuccessResponse, created_response, success_response

router = APIRouter(prefix="/auth", tags=["auth"])

RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE)]


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=SuccessResponse[UserResponse],
)
async def register(data: RegisterRequest) -> JSONResponse:
    user = await auth_service.register_user(data)
    return created_response(user, "Account created. We sent a verification code to your email")


@router.post("/verify-email")
async def verify_email(data: VerifyEmailRequest) -> JSONResponse:
    await auth_service.verify_email(data)
    return success_response(message="Email verified")


@router.post("/resend-verification")
async def resend_verification(data: EmailRequest) -> JSONResponse:
    await auth_service.resend_verification(data.email)
    return success_response(message="If that account needs verifying, we sent a new code")


@router.post("/login", response_model=SuccessResponse[LoginResponse])
async def login(data: LoginRequest, device: Device) -> JSONResponse:
    result, refresh_token = await auth_service.login_user(data, device)
    if refresh_token is None:
        return success_response(result, "Enter the code from your authenticator app")
    response = success_response(result, "User logged in successfully")
    set_refresh_cookie(response, refresh_token)
    return response


@router.post("/refresh", response_model=SuccessResponse[TokenResponse])
async def refresh(refresh_token: RefreshCookie = None) -> JSONResponse:
    result, new_refresh_token = await auth_service.refresh_access_token(refresh_token)
    response = success_response(result, "Token refreshed")
    set_refresh_cookie(response, new_refresh_token)
    return response


@router.post("/logout")
async def logout(refresh_token: RefreshCookie = None) -> JSONResponse:
    if refresh_token:
        await session_service.revoke_by_refresh_token(refresh_token)
    response = success_response(message="Logged out")
    clear_refresh_cookie(response)
    return response


@router.post("/logout-all")
async def logout_all(user: CurrentUser) -> JSONResponse:
    await session_service.revoke_all_sessions(user["_id"], "logout_all")
    response = success_response(message="Logged out on every device")
    clear_refresh_cookie(response)
    return response


@router.get("/me", response_model=SuccessResponse[UserResponse])
async def me(user: CurrentUser) -> JSONResponse:
    return success_response(auth_service.user_response(user))


@router.get("/sessions", response_model=SuccessResponse[list[SessionResponse]])
async def list_sessions(auth: CurrentAuth) -> JSONResponse:
    result = await session_service.list_sessions(auth.user["_id"], auth.session_id)
    return success_response(result)


@router.delete("/sessions/{session_id}")
async def revoke_session(session_id: str, user: CurrentUser) -> JSONResponse:
    await session_service.revoke_own_session(user["_id"], parse_object_id(session_id))
    return success_response(message="Session revoked")


@router.post("/sessions/revoke-others")
async def revoke_other_sessions(auth: CurrentAuth) -> JSONResponse:
    await session_service.revoke_all_sessions(
        auth.user["_id"], "revoked_by_user", except_session_id=auth.session_id
    )
    return success_response(message="Other sessions logged out")


@router.post("/forgot-password")
async def forgot_password(data: EmailRequest) -> JSONResponse:
    await auth_service.forgot_password(data.email)
    return success_response(message="If that email has an account, we sent a reset link")


@router.post("/reset-password")
async def reset_password(data: ResetPasswordRequest) -> JSONResponse:
    await auth_service.reset_password(data)
    return success_response(message="Password changed. Please log in")


@router.post("/change-password")
async def change_password(data: ChangePasswordRequest, auth: CurrentAuth) -> JSONResponse:
    await auth_service.change_password(auth, data)
    return success_response(message="Password changed")
