from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId

from app.core.collections import COL
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import new_random_token
from app.schemas.quizzes import ShareLinkResponse
from app.services.quizzes import get_owned_quiz
from app.utils.exceptions import BadRequestError, NotFoundError

EXPIRY = {
    "never": None,
    "1h": timedelta(hours=1),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}


def to_share_link_response(link: dict[str, Any]) -> ShareLinkResponse:
    return ShareLinkResponse(
        id=str(link["_id"]),
        token=link["token"],
        url=f"{get_settings().frontend_url}/play/{link['token']}",
        expires_at=link["expires_at"],
        created_at=link["created_at"],
    )


async def create_share_link(
    owner: dict[str, Any], quiz_id: ObjectId, expires_in: str
) -> ShareLinkResponse:
    quiz = await get_owned_quiz(owner["_id"], quiz_id)
    if quiz["status"] != "published":
        raise BadRequestError("Publish the quiz before sharing it")
    if quiz["visibility"] == "private":
        raise BadRequestError("Private quizzes can't be shared. Make it unlisted or public")

    now = datetime.now(UTC)
    lifetime = EXPIRY[expires_in]
    link = {
        "quiz_id": quiz_id,
        "token": new_random_token(),
        "created_by": owner["_id"],
        "created_at": now,
        "expires_at": now + lifetime if lifetime else None,
    }
    result = await get_db()[COL.share_links].insert_one(link)
    link["_id"] = result.inserted_id
    return to_share_link_response(link)


async def list_share_links(owner: dict[str, Any], quiz_id: ObjectId) -> list[ShareLinkResponse]:
    await get_owned_quiz(owner["_id"], quiz_id)
    cursor = get_db()[COL.share_links].find({"quiz_id": quiz_id}).sort("created_at", -1)
    return [to_share_link_response(link) for link in await cursor.to_list()]


async def delete_share_link(owner: dict[str, Any], quiz_id: ObjectId, link_id: ObjectId) -> None:
    await get_owned_quiz(owner["_id"], quiz_id)
    result = await get_db()[COL.share_links].delete_one({"_id": link_id, "quiz_id": quiz_id})
    if result.deleted_count == 0:
        raise NotFoundError("Share link not found")
