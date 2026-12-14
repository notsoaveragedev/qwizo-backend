from datetime import UTC, datetime, timedelta
from typing import Any

from pymongo.errors import DuplicateKeyError

from app.core.collections import COL
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import DeviceInfo
from app.core.logging import get_logger
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    hash_password,
    verify_password,
)
from app.integrations.mailer import send_email
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    RegisterRequest,
    TokenResponse,
    UserResponse,
    VerifyEmailRequest,
)
from app.services import auth_tokens, sessions
from app.utils.exceptions import BadRequestError, ConflictError, UnauthorizedError

logger = get_logger(__name__)

VERIFY_EMAIL = "verify_email"
CODE_TTL_MINUTES = 10
RESEND_COOLDOWN = timedelta(seconds=60)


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
    return await get_db()[COL.users].find_one({"email": email})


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


async def login_user(data: LoginRequest, device: DeviceInfo) -> tuple[LoginResponse, str]:
    user = await check_credentials(data.email, data.password)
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
