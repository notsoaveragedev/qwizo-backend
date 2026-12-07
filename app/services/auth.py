from datetime import UTC, datetime
from typing import Any

from pymongo.errors import DuplicateKeyError

from app.core.collections import COL
from app.core.db import get_db
from app.core.logging import get_logger
from app.core.security import hash_password
from app.schemas.auth import RegisterRequest, UserResponse
from app.utils.exceptions import ConflictError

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