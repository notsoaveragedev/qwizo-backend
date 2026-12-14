from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId

from app.core.collections import COL
from app.core.db import get_db
from app.core.security import hash_token, new_code, new_random_token, token_matches_hash

MAX_CODE_ATTEMPTS = 5


async def save_token(
    user_id: ObjectId, purpose: str, secret: str, ttl_minutes: int, data: dict[str, Any] | None
) -> None:
    tokens = get_db()[COL.auth_tokens]
    now = datetime.now(UTC)
    await tokens.delete_many({"user_id": user_id, "purpose": purpose})
    await tokens.insert_one(
        {
            "user_id": user_id,
            "purpose": purpose,
            "token_hash": hash_token(secret),
            "attempts": 0,
            "data": data or {},
            "created_at": now,
            "expires_at": now + timedelta(minutes=ttl_minutes),
        }
    )


async def create_code(
    user_id: ObjectId, purpose: str, ttl_minutes: int, data: dict[str, Any] | None = None
) -> str:
    code = new_code()
    await save_token(user_id, purpose, code, ttl_minutes, data)
    return code


async def create_link_token(user_id: ObjectId, purpose: str, ttl_minutes: int) -> str:
    token = new_random_token()
    await save_token(user_id, purpose, token, ttl_minutes, None)
    return token


async def use_code(user_id: ObjectId, purpose: str, code: str) -> dict[str, Any] | None:
    tokens = get_db()[COL.auth_tokens]
    saved_token = await tokens.find_one_and_update(
        {
            "user_id": user_id,
            "purpose": purpose,
            "expires_at": {"$gt": datetime.now(UTC)},
            "attempts": {"$lt": MAX_CODE_ATTEMPTS},
        },
        {"$inc": {"attempts": 1}},
    )
    if saved_token is None or not token_matches_hash(code, saved_token["token_hash"]):
        return None
    await tokens.delete_one({"_id": saved_token["_id"]})
    return saved_token


async def use_link_token(purpose: str, token: str) -> dict[str, Any] | None:
    return await get_db()[COL.auth_tokens].find_one_and_delete(
        {
            "token_hash": hash_token(token),
            "purpose": purpose,
            "expires_at": {"$gt": datetime.now(UTC)},
        }
    )


async def last_created_at(user_id: ObjectId, purpose: str) -> datetime | None:
    saved_token = await get_db()[COL.auth_tokens].find_one({"user_id": user_id, "purpose": purpose})
    return saved_token["created_at"] if saved_token else None
