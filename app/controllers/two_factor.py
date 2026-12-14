from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core.deps import CurrentUser, Device
from app.schemas.auth import (
    DisableTwoFactorRequest,
    LoginResponse,
    RecoveryCodesResponse,
    TwoFactorCodeRequest,
    TwoFactorLoginRequest,
    TwoFactorSetupResponse,
)
from app.services import auth as auth_service
from app.services import two_factor
from app.utils.cookies import set_refresh_cookie
from app.utils.responses import SuccessResponse, success_response

router = APIRouter(prefix="/auth/2fa", tags=["two-factor"])


@router.post("/verify", response_model=SuccessResponse[LoginResponse])
async def verify_login(data: TwoFactorLoginRequest, device: Device) -> JSONResponse:
    result, refresh_token = await auth_service.login_with_two_factor(data, device)
    response = success_response(result, "User logged in successfully")
    set_refresh_cookie(response, refresh_token)
    return response


@router.post("/setup", response_model=SuccessResponse[TwoFactorSetupResponse])
async def setup(user: CurrentUser) -> JSONResponse:
    result = await two_factor.start_setup(user)
    return success_response(result, "Scan the QR code, then confirm with a code")


@router.post("/enable", response_model=SuccessResponse[RecoveryCodesResponse])
async def enable(data: TwoFactorCodeRequest, user: CurrentUser) -> JSONResponse:
    result = await two_factor.enable(user, data.code)
    return success_response(result, "Two-factor authentication is on. Save your recovery codes")


@router.post("/disable")
async def disable(data: DisableTwoFactorRequest, user: CurrentUser) -> JSONResponse:
    await two_factor.disable(user, data.password, data.code)
    return success_response(message="Two-factor authentication is off")


@router.post("/recovery-codes", response_model=SuccessResponse[RecoveryCodesResponse])
async def regenerate_recovery_codes(data: TwoFactorCodeRequest, user: CurrentUser) -> JSONResponse:
    result = await two_factor.regenerate_recovery_codes(user, data.code)
    return success_response(result, "New recovery codes. The old ones no longer work")
