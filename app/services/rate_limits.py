from datetime import UTC, datetime, timedelta

from bson import ObjectId
from pymongo import ReturnDocument

from app.core.collections import COL
from app.core.db import get_db
from app.utils.exceptions import TooManyRequestsError


async def check_limit(action: str, user_id: ObjectId, limit: int, window: timedelta) -> None:
    now = datetime.now(UTC)
    window_number = int(now.timestamp() // window.total_seconds())
    counter = await get_db()[COL.rate_limits].find_one_and_update(
        {"_id": f"{action}:{user_id}:{window_number}"},
        {"$inc": {"count": 1}, "$setOnInsert": {"expires_at": now + window}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    if counter["count"] > limit:
        raise TooManyRequestsError("You're doing that too often. Try again later")
