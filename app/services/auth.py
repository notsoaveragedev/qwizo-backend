from datetime import UTC, datetime
from typing import Any

from pymongo.errors import DuplicateKeyError

from app.core.collections import COL
from app.core.config import get_settings
from app.core.db import get_db
from app.core.logging import get_logger
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    hash_password,
    verify_password,
)
from app.schemas.auth import LoginRequest, LoginResponse, RegisterRequest, UserResponse
from app.utils.exceptions import ConflictError, UnauthorizedError

logger = get_logger(__name__)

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
    return user_response(user)

async def login_user(data: LoginRequest) -> LoginResponse:
    user = await get_db()[COL.users].find_one({"email": data.email})
    password_hash = user["password_hash"] if user else DUMMY_PASSWORD_HASH
    password_valid = await verify_password(data.password, password_hash)
    if not user or not password_valid:
        raise UnauthorizedError("Invalid email or password")

    return LoginResponse(
        access_token=create_access_token(str(user["_id"])),
        expires_in=get_settings().access_token_expiry_minutes * 60,
        user=user_response(user),
    )
