from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId

from app.core.collections import COL
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import DeviceInfo
from app.core.logging import get_logger
from app.core.security import hash_token, new_random_token
from app.schemas.auth import SessionResponse
from app.utils.exceptions import NotFoundError, UnauthorizedError

logger = get_logger(__name__)

REUSE_GRACE = timedelta(seconds=10)


async def create_session(user_id: ObjectId, device: DeviceInfo) -> tuple[str, str]:
    now = datetime.now(UTC)
    refresh_token = new_random_token()
    session = {
        "user_id": user_id,
        "refresh_token_hash": hash_token(refresh_token),
        "previous_token_hash": None,
        "ip": device.ip,
        "user_agent": device.user_agent,
        "created_at": now,
        "last_active_at": now,
        "expires_at": now + timedelta(days=get_settings().refresh_token_ttl_days),
        "revoked_at": None,
    }
    result = await get_db()[COL.sessions].insert_one(session)
    return str(result.inserted_id), refresh_token


async def rotate_refresh_token(refresh_token: str) -> tuple[ObjectId, str, str]:
    sessions = get_db()[COL.sessions]
    now = datetime.now(UTC)
    token_hash = hash_token(refresh_token)

    session = await sessions.find_one(
        {"refresh_token_hash": token_hash, "revoked_at": None, "expires_at": {"$gt": now}}
    )
    if session is None:
        await revoke_if_reused(token_hash)
        raise UnauthorizedError("Please log in again")

    new_refresh_token = new_random_token()
    result = await sessions.update_one(
        {"_id": session["_id"], "refresh_token_hash": token_hash},
        {
            "$set": {
                "refresh_token_hash": hash_token(new_refresh_token),
                "previous_token_hash": token_hash,
                "rotated_at": now,
                "last_active_at": now,
            }
        },
    )
    if result.modified_count == 0:
        raise UnauthorizedError("Please log in again")
    return session["user_id"], str(session["_id"]), new_refresh_token


async def revoke_if_reused(token_hash: str) -> None:
    session = await get_db()[COL.sessions].find_one(
        {"previous_token_hash": token_hash, "revoked_at": None}
    )
    if session is not None and datetime.now(UTC) - session["rotated_at"] > REUSE_GRACE:
        await revoke_session(session["_id"], "reuse_detected")
        logger.warning("refresh_token_reuse", session_id=str(session["_id"]))


async def revoke_session(session_id: ObjectId, reason: str) -> None:
    await get_db()[COL.sessions].update_one(
        {"_id": session_id, "revoked_at": None},
        {"$set": {"revoked_at": datetime.now(UTC), "revoke_reason": reason}},
    )


async def revoke_by_refresh_token(refresh_token: str) -> None:
    session = await get_db()[COL.sessions].find_one(
        {"refresh_token_hash": hash_token(refresh_token)}
    )
    if session is not None:
        await revoke_session(session["_id"], "logout")


async def revoke_all_sessions(
    user_id: ObjectId, reason: str, except_session_id: str | None = None
) -> None:
    query: dict[str, Any] = {"user_id": user_id, "revoked_at": None}
    if except_session_id is not None:
        query["_id"] = {"$ne": ObjectId(except_session_id)}
    await get_db()[COL.sessions].update_many(
        query, {"$set": {"revoked_at": datetime.now(UTC), "revoke_reason": reason}}
    )


async def list_sessions(user_id: ObjectId, current_session_id: str) -> list[SessionResponse]:
    cursor = (
        get_db()[COL.sessions]
        .find({"user_id": user_id, "revoked_at": None, "expires_at": {"$gt": datetime.now(UTC)}})
        .sort("last_active_at", -1)
    )
    return [
        SessionResponse(
            id=str(session["_id"]),
            ip=session["ip"],
            user_agent=session["user_agent"],
            created_at=session["created_at"],
            last_active_at=session["last_active_at"],
            is_current=str(session["_id"]) == current_session_id,
        )
        for session in await cursor.to_list()
    ]


async def revoke_own_session(user_id: ObjectId, session_id: ObjectId) -> None:
    session = await get_db()[COL.sessions].find_one(
        {"_id": session_id, "user_id": user_id, "revoked_at": None}
    )
    if session is None:
        raise NotFoundError("Session not found")
    await revoke_session(session_id, "revoked_by_user")
