from typing import Any

import socketio
from bson import ObjectId

from app.core.config import get_settings
from app.core.deps import auth_from_token
from app.services.play import find_valid_share_link, get_playable_quiz
from app.utils.exceptions import AppError
from app.utils.ids import parse_object_id

sio = socketio.AsyncServer(async_mode="asgi", cors_allowed_origins=get_settings().cors_origins)


def user_room(user_id: Any) -> str:
    return f"user:{user_id}"


def quiz_room(quiz_id: Any) -> str:
    return f"quiz:{quiz_id}"


@sio.event
async def connect(sid: str, environ: dict, auth: dict | None) -> None:
    token = auth.get("token") if isinstance(auth, dict) else None
    if not token:
        return
    try:
        user_auth = await auth_from_token(token)
    except AppError as exc:
        raise socketio.exceptions.ConnectionRefusedError("unauthorized") from exc
    await sio.enter_room(sid, user_room(user_auth.user["_id"]))


async def watchable_quiz_id(data: Any) -> ObjectId | None:
    if not isinstance(data, dict):
        return None
    try:
        quiz_id = parse_object_id(str(data.get("quiz_id", "")))
        await get_playable_quiz(quiz_id, await find_valid_share_link(data.get("share")))
    except AppError:
        return None
    return quiz_id


@sio.on("leaderboard:join")
async def join_leaderboard(sid: str, data: Any) -> dict:
    quiz_id = await watchable_quiz_id(data)
    if quiz_id is None:
        return {"ok": False}
    await sio.enter_room(sid, quiz_room(quiz_id))
    return {"ok": True}


@sio.on("leaderboard:leave")
async def leave_leaderboard(sid: str, data: Any) -> None:
    if isinstance(data, dict):
        await sio.leave_room(sid, quiz_room(data.get("quiz_id", "")))
