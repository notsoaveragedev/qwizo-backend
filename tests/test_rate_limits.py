from datetime import timedelta

import pytest
from bson import ObjectId

from app.core.collections import COL
from app.core.db import get_db
from app.services.rate_limits import check_limit
from app.utils.exceptions import TooManyRequestsError

HOUR = timedelta(hours=1)


async def test_limit_allows_up_to_the_limit_then_refuses() -> None:
    user_id = ObjectId()
    await check_limit("test", user_id, 2, HOUR)
    await check_limit("test", user_id, 2, HOUR)

    with pytest.raises(TooManyRequestsError):
        await check_limit("test", user_id, 2, HOUR)


async def test_each_user_and_action_has_its_own_counter() -> None:
    first, second = ObjectId(), ObjectId()
    await check_limit("test", first, 1, HOUR)

    await check_limit("test", second, 1, HOUR)
    await check_limit("other", first, 1, HOUR)


async def test_counter_expires_by_itself() -> None:
    await check_limit("test", ObjectId(), 1, HOUR)

    counter = await get_db()[COL.rate_limits].find_one({})
    assert counter is not None
    assert counter["count"] == 1
    assert "expires_at" in counter
