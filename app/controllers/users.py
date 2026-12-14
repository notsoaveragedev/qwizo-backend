from fastapi import APIRouter, UploadFile
from fastapi.responses import JSONResponse

from app.core.deps import CurrentAuth, CurrentUser
from app.schemas.users import (
    ChangeEmailRequest,
    CodeRequest,
    DeleteAccountRequest,
    ExportResponse,
    MeResponse,
    ProfileUpdate,
    PublicProfileResponse,
    UserSettingsUpdate,
)
from app.services import users as user_service
from app.utils.cookies import clear_refresh_cookie
from app.utils.responses import SuccessResponse, success_response

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=SuccessResponse[MeResponse])
async def get_me(user: CurrentUser) -> JSONResponse:
    return success_response(user_service.to_me_response(user))


@router.patch("/me", response_model=SuccessResponse[MeResponse])
async def update_profile(data: ProfileUpdate, user: CurrentUser) -> JSONResponse:
    result = await user_service.update_profile(user, data)
    return success_response(result, "Profile updated")


@router.patch("/me/settings", response_model=SuccessResponse[MeResponse])
async def update_user_settings(data: UserSettingsUpdate, user: CurrentUser) -> JSONResponse:
    result = await user_service.update_settings(user, data)
    return success_response(result, "Settings saved")


@router.post("/me/avatar", response_model=SuccessResponse[MeResponse])
async def upload_avatar(file: UploadFile, user: CurrentUser) -> JSONResponse:
    content = await file.read(user_service.MAX_AVATAR_BYTES + 1)
    result = await user_service.upload_avatar(user, content)
    return success_response(result, "Avatar updated")


@router.post("/me/email")
async def start_email_change(data: ChangeEmailRequest, user: CurrentUser) -> JSONResponse:
    await user_service.start_email_change(user, data)
    return success_response(message="We sent a code to your new email")


@router.post("/me/email/verify", response_model=SuccessResponse[MeResponse])
async def confirm_email_change(data: CodeRequest, auth: CurrentAuth) -> JSONResponse:
    result = await user_service.confirm_email_change(auth, data.code)
    return success_response(result, "Email changed")


@router.post("/me/export", response_model=SuccessResponse[ExportResponse])
async def export_my_data(auth: CurrentAuth) -> JSONResponse:
    result = await user_service.export_my_data(auth)
    return success_response(result, "Your download link works for 5 minutes")


@router.delete("/me")
async def delete_account(data: DeleteAccountRequest, user: CurrentUser) -> JSONResponse:
    await user_service.delete_account(user, data)
    response = success_response(message="Your account was deleted")
    clear_refresh_cookie(response)
    return response


@router.get("/{username}", response_model=SuccessResponse[PublicProfileResponse])
async def get_public_profile(username: str) -> JSONResponse:
    return success_response(await user_service.get_public_profile(username))
