from dataclasses import dataclass
from typing import Annotated, Any

from bson import ObjectId
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.collections import COL
from app.core.db import get_db
from app.core.security import decode_jwt_token
from app.utils.exceptions import UnauthorizedError

bearer = HTTPBearer(auto_error=False)


@dataclass
class Auth:
    user: dict[str, Any]
    session_id: str


@dataclass
class DeviceInfo:
    ip: str | None
    user_agent: str | None


def get_bearer_token(
    header: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str | None:
    return header.credentials if header else None


def has_valid_ids(payload: dict[str, Any]) -> bool:
    return ObjectId.is_valid(payload.get("sub")) and ObjectId.is_valid(payload.get("sid"))


async def auth_from_token(token: str) -> Auth:
    payload = decode_jwt_token(token, "access")
    if payload is None or not has_valid_ids(payload):
        raise UnauthorizedError("Your session expired. Please log in again")

    session = await get_db()[COL.sessions].find_one(
        {"_id": ObjectId(payload["sid"]), "revoked_at": None}
    )
    if session is None:
        raise UnauthorizedError("Your session expired. Please log in again")

    user = await get_db()[COL.users].find_one({"_id": ObjectId(payload["sub"])})
    if user is None or user.get("deleted_at"):
        raise UnauthorizedError()
    return Auth(user=user, session_id=payload["sid"])


async def get_auth(token: Annotated[str | None, Depends(get_bearer_token)]) -> Auth:
    if token is None:
        raise UnauthorizedError()
    return await auth_from_token(token)


async def get_optional_auth(
    token: Annotated[str | None, Depends(get_bearer_token)],
) -> Auth | None:
    if token is None:
        return None
    return await auth_from_token(token)


async def get_current_user(auth: Annotated[Auth, Depends(get_auth)]) -> dict[str, Any]:
    return auth.user


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def get_device_info(request: Request) -> DeviceInfo:
    return DeviceInfo(ip=client_ip(request), user_agent=request.headers.get("user-agent"))


CurrentAuth = Annotated[Auth, Depends(get_auth)]
OptionalAuth = Annotated[Auth | None, Depends(get_optional_auth)]
CurrentUser = Annotated[dict[str, Any], Depends(get_current_user)]
Device = Annotated[DeviceInfo, Depends(get_device_info)]
