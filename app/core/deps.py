from typing import Annotated, Any

from bson import ObjectId
from fastapi import Depends, Request

from app.core.collections import COL
from app.core.db import get_db
from app.core.security import decode_jwt_token
from app.utils.exceptions import UnauthorizedError


def get_bearer_token(request: Request) -> str | None:
    parts = request.headers.get("Authorization", "").split(" ")
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        return None
    return parts[1]


async def get_current_user(
    token: Annotated[str | None, Depends(get_bearer_token)],
) -> dict[str, Any]:
    if not token:
        raise UnauthorizedError("Authorization header missing or invalid. Please log in.")
    payload = decode_jwt_token(token, "access")
    if not payload:
        raise UnauthorizedError("Your session has expired. Please log in again.")

    user_id = payload.get("sub")
    if not ObjectId.is_valid(user_id):
        raise UnauthorizedError("Invalid token. Please log in again.")
    user = await get_db()[COL.users].find_one({"_id": ObjectId(user_id)})
    if not user:
        raise UnauthorizedError("User not found. Please log in again.")
    return user


CurrentUser = Annotated[dict[str, Any], Depends(get_current_user)]
