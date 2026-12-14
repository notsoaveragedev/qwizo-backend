import asyncio
import io
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from botocore.exceptions import ClientError
from bson import ObjectId
from PIL import Image, ImageOps, UnidentifiedImageError
from pymongo.errors import DuplicateKeyError

from app.core.collections import COL
from app.core.db import get_db
from app.core.deps import Auth
from app.core.logging import get_logger
from app.core.security import verify_password
from app.integrations import storage
from app.integrations.mailer import send_email
from app.schemas.users import (
    ChangeEmailRequest,
    DeleteAccountRequest,
    ExportResponse,
    MeResponse,
    NotificationSettings,
    Preferences,
    Privacy,
    ProfileUpdate,
    PublicProfileResponse,
    UserSettingsUpdate,
)
from app.services import auth_tokens, sessions, two_factor
from app.services.auth import RESEND_COOLDOWN, duplicate_field
from app.services.rate_limits import check_limit
from app.utils.exceptions import BadRequestError, ConflictError, NotFoundError

CHANGE_EMAIL = "change_email"
CODE_TTL_MINUTES = 10
MAX_AVATAR_BYTES = 2 * 1024 * 1024
MAX_AVATAR_PIXELS = 25_000_000
AVATAR_SIZE = (256, 256)
EXPORT_LINK_SECONDS = 300
EXPORTS_PER_HOUR = 3

logger = get_logger(__name__)


def to_me_response(user: dict[str, Any]) -> MeResponse:
    return MeResponse(
        id=str(user["_id"]),
        username=user["username"],
        email=user["email"],
        display_name=user["display_name"],
        avatar_url=user.get("avatar_url"),
        bio=user.get("bio", ""),
        website=user.get("website", ""),
        location=user.get("location", ""),
        is_email_verified=user["is_email_verified"],
        has_password=user.get("password_hash") is not None,
        two_factor_enabled=two_factor.is_enabled(user),
        oauth_providers=[account["provider"] for account in user.get("oauth_accounts", [])],
        preferences=Preferences(**user.get("preferences", {})),
        privacy=Privacy(**user.get("privacy", {})),
        notifications=NotificationSettings(**user.get("notifications", {})),
        created_at=user["created_at"],
    )


async def get_user(user_id: ObjectId) -> dict[str, Any]:
    user = await get_db()[COL.users].find_one({"_id": user_id})
    if user is None:
        raise NotFoundError("User not found")
    return user


async def update_fields(user_id: ObjectId, fields: dict[str, Any]) -> MeResponse:
    fields["updated_at"] = datetime.now(UTC)
    try:
        await get_db()[COL.users].update_one({"_id": user_id}, {"$set": fields})
    except DuplicateKeyError as exc:
        field = duplicate_field(exc)
        message = "This username is taken" if field == "username" else "Email already registered"
        raise ConflictError(message, {"field": field}) from exc
    return to_me_response(await get_user(user_id))


async def update_profile(user: dict[str, Any], data: ProfileUpdate) -> MeResponse:
    return await update_fields(user["_id"], data.model_dump(exclude_none=True))


async def update_settings(user: dict[str, Any], data: UserSettingsUpdate) -> MeResponse:
    fields = {
        f"{section}.{key}": value
        for section, values in data.model_dump(exclude_none=True).items()
        for key, value in values.items()
    }
    return await update_fields(user["_id"], fields)


def make_avatar(content: bytes) -> bytes:
    try:
        image = Image.open(io.BytesIO(content))
        if image.width * image.height > MAX_AVATAR_PIXELS:
            raise BadRequestError("That image is too large")
        image.load()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise BadRequestError("That file isn't an image we can read") from exc

    image = ImageOps.exif_transpose(image)
    image = image.convert("RGBA")
    image.thumbnail(AVATAR_SIZE)
    output = io.BytesIO()
    image.save(output, format="WEBP", quality=85)
    return output.getvalue()


async def delete_old_avatar(url: str) -> None:
    try:
        await storage.delete_public_file(url)
    except ClientError:
        logger.warning("old_avatar_not_deleted", url=url)


async def upload_avatar(user: dict[str, Any], content: bytes) -> MeResponse:
    if len(content) > MAX_AVATAR_BYTES:
        raise BadRequestError("Avatar must be 2 MB or smaller")
    avatar = await asyncio.to_thread(make_avatar, content)
    key = f"{storage.AVATARS}/{user['_id']}/{secrets.token_hex(8)}.webp"
    await storage.save_file(key, avatar, "image/webp")
    me = await update_fields(user["_id"], {"avatar_url": storage.public_url(key)})
    if user.get("avatar_url"):
        await delete_old_avatar(user["avatar_url"])
    return me


async def export_my_data(auth: Auth) -> ExportResponse:
    user = auth.user
    await check_limit("export", user["_id"], EXPORTS_PER_HOUR, timedelta(hours=1))
    data = {
        "exported_at": datetime.now(UTC).isoformat(),
        "profile": to_me_response(user).model_dump(mode="json"),
        "sessions": [
            session.model_dump(mode="json")
            for session in await sessions.list_sessions(user["_id"], auth.session_id)
        ],
    }
    key = f"{storage.EXPORTS}/{user['_id']}/{secrets.token_hex(8)}.json"
    await storage.save_file(
        key, json.dumps(data, indent=2).encode(), "application/json", storage.NO_CACHE
    )
    url = storage.download_url(key, "qwizo-export.json", EXPORT_LINK_SECONDS)
    return ExportResponse(download_url=url, expires_in=EXPORT_LINK_SECONDS)


async def start_email_change(user: dict[str, Any], data: ChangeEmailRequest) -> None:
    if not await verify_password(data.password, user["password_hash"]):
        raise BadRequestError("Wrong password", {"field": "password"})
    if data.new_email == user["email"]:
        raise BadRequestError("That's already your email", {"field": "new_email"})
    if await get_db()[COL.users].find_one({"email": data.new_email}):
        raise ConflictError("Email already registered", {"field": "new_email"})

    last_sent = await auth_tokens.last_created_at(user["_id"], CHANGE_EMAIL)
    if last_sent and datetime.now(UTC) - last_sent < RESEND_COOLDOWN:
        raise BadRequestError("Wait a minute before asking for another code")

    code = await auth_tokens.create_code(
        user["_id"], CHANGE_EMAIL, CODE_TTL_MINUTES, data={"new_email": data.new_email}
    )
    await send_email(
        data.new_email,
        "Confirm your new qwizo email",
        f"Your code is {code}. It expires in {CODE_TTL_MINUTES} minutes.",
    )


async def confirm_email_change(auth: Auth, code: str) -> MeResponse:
    user = auth.user
    saved_token = await auth_tokens.use_code(user["_id"], CHANGE_EMAIL, code)
    if saved_token is None:
        raise BadRequestError("Invalid or expired code")

    new_email = saved_token["data"]["new_email"]
    result = await update_fields(user["_id"], {"email": new_email, "is_email_verified": True})
    await send_email(
        user["email"],
        "Your qwizo email was changed",
        f"Your account email is now {new_email}. If this wasn't you, contact support.",
    )
    await sessions.revoke_all_sessions(
        user["_id"], "email_changed", except_session_id=auth.session_id
    )
    return result


async def get_public_profile(username: str) -> PublicProfileResponse:
    user = await get_db()[COL.users].find_one({"username": username.lower(), "deleted_at": None})
    if user is None or not Privacy(**user.get("privacy", {})).public_profile:
        raise NotFoundError("User not found")
    return PublicProfileResponse(
        username=user["username"],
        display_name=user["display_name"],
        avatar_url=user.get("avatar_url"),
        bio=user.get("bio", ""),
        website=user.get("website", ""),
        location=user.get("location", ""),
        created_at=user["created_at"],
    )


async def delete_account(user: dict[str, Any], data: DeleteAccountRequest) -> None:
    if data.confirm_email != user["email"]:
        raise BadRequestError("Type your email to confirm", {"field": "confirm_email"})
    if not await verify_password(data.password, user["password_hash"]):
        raise BadRequestError("Wrong password", {"field": "password"})

    user_id = user["_id"]
    await get_db()[COL.users].update_one(
        {"_id": user_id},
        {
            "$set": {
                "deleted_at": datetime.now(UTC),
                "email": f"{user_id}@deleted.invalid",
                "username": f"deleted_{user_id}",
                "deleted_email": user["email"],
                "deleted_username": user["username"],
            }
        },
    )
    await sessions.revoke_all_sessions(user_id, "account_deleted")
    await take_quizzes_offline(user_id)


async def take_quizzes_offline(owner_id: ObjectId) -> None:
    quizzes = get_db()[COL.quizzes]
    quiz_ids = await quizzes.distinct("_id", {"owner_id": owner_id})
    await quizzes.update_many(
        {"owner_id": owner_id, "status": "published"},
        {"$set": {"status": "archived", "arena_listed": False}},
    )
    await get_db()[COL.share_links].delete_many({"quiz_id": {"$in": quiz_ids}})
