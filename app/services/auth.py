from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.core.collections import COL
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import Auth, DeviceInfo
from app.core.logging import get_logger
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    create_jwt_token,
    decode_jwt_token,
    hash_password,
    verify_password,
)
from app.integrations.mailer import send_email
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
    TwoFactorLoginRequest,
    UserResponse,
    VerifyEmailRequest,
)
from app.services import auth_tokens, sessions, two_factor
from app.utils.exceptions import BadRequestError, ConflictError, UnauthorizedError

logger = get_logger(__name__)

VERIFY_EMAIL = "verify_email"
RESET_PASSWORD = "reset_password"
CODE_TTL_MINUTES = 10
RESET_TTL_MINUTES = 30
RESEND_COOLDOWN = timedelta(seconds=60)
PRE_AUTH_TTL = timedelta(minutes=5)


def user_response(user: dict[str, Any]) -> UserResponse:
    return UserResponse(
        id=str(user["_id"]),
        username=user["username"],
        email=user["email"],
        display_name=user["display_name"],
        is_email_verified=user["is_email_verified"],
        created_at=user["created_at"],
    )


def duplicate_field(exc: DuplicateKeyError) -> str:
    key_pattern = exc.details.get("keyPattern", {}) if exc.details else {}
    return "username" if "username" in key_pattern else "email"


def access_token_expires_in() -> int:
    return get_settings().access_token_expiry_minutes * 60


async def find_user_by_email(email: str) -> dict[str, Any] | None:
    return await get_db()[COL.users].find_one({"email": email, "deleted_at": None})


async def register_user(data: RegisterRequest) -> UserResponse:
    now = datetime.now(UTC)
    user = {
        "username": data.username,
        "email": data.email,
        "display_name": data.username,
        "password_hash": await hash_password(data.password),
        "is_email_verified": False,
        "created_at": now,
        "updated_at": now,
    }
    try:
        result = await get_db()[COL.users].insert_one(user)
    except DuplicateKeyError as exc:
        field = duplicate_field(exc)
        message = "This username is taken" if field == "username" else "Email already registered"
        raise ConflictError(message, {"field": field}) from exc

    user["_id"] = result.inserted_id
    logger.info("user_registered", user_id=str(result.inserted_id))
    await send_verification_code(user)
    return user_response(user)


async def send_verification_code(user: dict[str, Any]) -> None:
    code = await auth_tokens.create_code(user["_id"], VERIFY_EMAIL, CODE_TTL_MINUTES)
    await send_email(
        user["email"],
        "Your qwizo verification code",
        f"Your code is {code}. It expires in {CODE_TTL_MINUTES} minutes.",
    )


async def verify_email(data: VerifyEmailRequest) -> None:
    user = await find_user_by_email(data.email)
    if user is None or user["is_email_verified"]:
        raise BadRequestError("Invalid or expired code")
    if await auth_tokens.use_code(user["_id"], VERIFY_EMAIL, data.code) is None:
        raise BadRequestError("Invalid or expired code")

    await get_db()[COL.users].update_one(
        {"_id": user["_id"]},
        {"$set": {"is_email_verified": True, "updated_at": datetime.now(UTC)}},
    )


async def resend_verification(email: str) -> None:
    user = await find_user_by_email(email)
    if user is None or user["is_email_verified"]:
        return
    last_sent = await auth_tokens.last_created_at(user["_id"], VERIFY_EMAIL)
    if last_sent and datetime.now(UTC) - last_sent < RESEND_COOLDOWN:
        return
    await send_verification_code(user)


async def check_credentials(email: str, password: str) -> dict[str, Any]:
    user = await find_user_by_email(email)
    password_hash = user["password_hash"] if user else DUMMY_PASSWORD_HASH
    password_valid = await verify_password(password, password_hash)
    if not user or not password_valid:
        raise UnauthorizedError("Invalid email or password")
    return user


async def start_session(user: dict[str, Any], device: DeviceInfo) -> tuple[LoginResponse, str]:
    session_id, refresh_token = await sessions.create_session(user["_id"], device)
    logger.info("user_logged_in", user_id=str(user["_id"]), session_id=session_id)
    login = LoginResponse(
        access_token=create_access_token(str(user["_id"]), session_id),
        expires_in=access_token_expires_in(),
        user=user_response(user),
    )
    return login, refresh_token


async def login_user(data: LoginRequest, device: DeviceInfo) -> tuple[LoginResponse, str | None]:
    user = await check_credentials(data.email, data.password)
    if two_factor.is_enabled(user):
        login = LoginResponse(status="two_factor_required", pre_auth_token=pre_auth_token(user))
        return login, None
    return await start_session(user, device)


def pre_auth_token(user: dict[str, Any]) -> str:
    return create_jwt_token(str(user["_id"]), "pre_auth", PRE_AUTH_TTL)


async def login_with_two_factor(
    data: TwoFactorLoginRequest, device: DeviceInfo
) -> tuple[LoginResponse, str]:
    payload = decode_jwt_token(data.pre_auth_token, "pre_auth")
    if payload is None or not ObjectId.is_valid(payload.get("sub")):
        raise UnauthorizedError("Your login expired. Please log in again")
    user = await get_db()[COL.users].find_one({"_id": ObjectId(payload["sub"]), "deleted_at": None})
    if user is None:
        raise UnauthorizedError()

    await two_factor.count_attempt(user["_id"])
    if not await two_factor.check_code(user, data.code):
        raise UnauthorizedError("Wrong code")
    await two_factor.clear_attempts(user["_id"])
    return await start_session(user, device)


async def refresh_access_token(refresh_token: str | None) -> tuple[TokenResponse, str]:
    if not refresh_token:
        raise UnauthorizedError("Please log in again")
    user_id, session_id, new_refresh_token = await sessions.rotate_refresh_token(refresh_token)
    token = TokenResponse(
        access_token=create_access_token(str(user_id), session_id),
        expires_in=access_token_expires_in(),
    )
    return token, new_refresh_token


async def forgot_password(email: str) -> None:
    user = await find_user_by_email(email)
    if user is None:
        return
    token = await auth_tokens.create_link_token(user["_id"], RESET_PASSWORD, RESET_TTL_MINUTES)
    link = f"{get_settings().frontend_url}/reset-password/{token}"
    await send_email(
        user["email"],
        "Reset your qwizo password",
        f"Choose a new password here: {link}\nThe link expires in {RESET_TTL_MINUTES} minutes.",
    )


async def set_new_password(user_id: ObjectId, password: str) -> None:
    await get_db()[COL.users].update_one(
        {"_id": user_id},
        {"$set": {"password_hash": await hash_password(password), "updated_at": datetime.now(UTC)}},
    )


async def reset_password(data: ResetPasswordRequest) -> None:
    saved_token = await auth_tokens.use_link_token(RESET_PASSWORD, data.token)
    if saved_token is None:
        raise BadRequestError("This reset link is invalid or has expired")

    await set_new_password(saved_token["user_id"], data.password)
    await sessions.revoke_all_sessions(saved_token["user_id"], "password_reset")
    logger.info("password_reset", user_id=str(saved_token["user_id"]))


async def change_password(auth: Auth, data: ChangePasswordRequest) -> None:
    if not await verify_password(data.current_password, auth.user["password_hash"]):
        raise BadRequestError("Current password is wrong", {"field": "current_password"})

    await set_new_password(auth.user["_id"], data.new_password)
    await sessions.revoke_all_sessions(
        auth.user["_id"], "password_changed", except_session_id=auth.session_id
    )
    logger.info("password_changed", user_id=str(auth.user["_id"]))
