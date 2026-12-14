import base64
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from bson import ObjectId
from httpx import AsyncClient
from pymongo.errors import DuplicateKeyError

from app.core.collections import COL
from app.core.db import get_db
from app.services import arena
from tests.helpers import PASSWORD, signed_in
from tests.test_publish_share import verify_email
from tests.test_quizzes import QUIZZES, create_quiz, mcq

ARENA = "/api/v1/arena"


def iso(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).isoformat()


async def creator(client: AsyncClient) -> dict[str, str]:
    owner = await signed_in(client, "owner")
    await verify_email(client, "owner")
    return owner


async def listed_quiz(
    client: AsyncClient,
    owner: dict[str, str],
    title: str,
    schedule: dict | None = None,
    category: str = "Maths",
) -> dict[str, Any]:
    quiz = await create_quiz(client, owner, title=title, questions=[mcq()])
    url = f"{QUIZZES}/{quiz['id']}"
    body: dict[str, Any] = {"visibility": "public", "category": category}
    if schedule:
        body["schedule"] = schedule
    await client.patch(f"{url}/settings", json=body, headers=owner)
    await client.post(f"{url}/publish", headers=owner)
    res = await client.patch(f"{url}/arena", json={"listed": True}, headers=owner)
    assert res.status_code == 200, res.text
    return quiz


async def finish_quiz(client: AsyncClient, quiz_id: str, player: dict[str, str]) -> None:
    attempt = await client.post(f"/api/v1/play/quizzes/{quiz_id}/attempts", json={}, headers=player)
    await client.post(f"/api/v1/attempts/{attempt.json()['data']['id']}/submit", headers=player)


async def titles(client: AsyncClient, **params: Any) -> list[str]:
    page = (await client.get(ARENA, params=params)).json()["data"]
    return [quiz["title"] for quiz in page["items"]]


async def test_listing_needs_public_published_and_a_category(client: AsyncClient) -> None:
    owner = await creator(client)
    quiz = await create_quiz(client, owner)

    res = await client.patch(f"{QUIZZES}/{quiz['id']}/arena", json={"listed": True}, headers=owner)
    assert res.status_code == 400
    assert len(res.json()["details"]["problems"]) == 3

    unlist = await client.patch(
        f"{QUIZZES}/{quiz['id']}/arena", json={"listed": False}, headers=owner
    )
    assert unlist.status_code == 200


async def test_only_the_owner_can_list(client: AsyncClient) -> None:
    owner = await creator(client)
    quiz = await create_quiz(client, owner)
    stranger = await signed_in(client, "stranger")

    res = await client.patch(
        f"{QUIZZES}/{quiz['id']}/arena", json={"listed": True}, headers=stranger
    )
    assert res.status_code == 404


async def test_cursor_pagination_walks_every_quiz_once(client: AsyncClient) -> None:
    owner = await creator(client)
    for i in range(5):
        await listed_quiz(client, owner, f"Quiz {i}")

    seen, cursor = [], None
    while True:
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = (await client.get(ARENA, params=params)).json()["data"]
        seen += [quiz["title"] for quiz in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert seen == [f"Quiz {i}" for i in reversed(range(5))]
    assert (await client.get(ARENA, params={"cursor": "garbage"})).status_code == 400


async def test_popular_sort_and_category_filter(client: AsyncClient) -> None:
    owner = await creator(client)
    quiet = await listed_quiz(client, owner, "Quiet")
    played = await listed_quiz(client, owner, "Played", category="Science")
    player = await signed_in(client, "player")
    await finish_quiz(client, played["id"], player)

    assert await titles(client, sort="popular") == ["Played", "Quiet"]
    assert await titles(client, category="Science") == ["Played"]
    assert quiet["id"] != played["id"]


async def test_status_filter_and_text_search(client: AsyncClient) -> None:
    owner = await creator(client)
    await listed_quiz(client, owner, "Photosynthesis basics")
    later = {"starts_at": iso(timedelta(days=1)), "ends_at": iso(timedelta(days=2))}
    await listed_quiz(client, owner, "World history final", later)

    upcoming = (await client.get(ARENA, params={"status": "upcoming"})).json()["data"]["items"]
    assert [quiz["title"] for quiz in upcoming] == ["World history final"]
    assert upcoming[0]["status"] == "upcoming"
    assert await titles(client, status="open") == ["Photosynthesis basics"]
    assert await titles(client, search="photosynthesis") == ["Photosynthesis basics"]

    stats = (await client.get(f"{ARENA}/stats")).json()["data"]
    assert stats == {"live": 0, "upcoming": 1, "listed": 2}


async def test_only_an_end_date_counts_as_live_everywhere(client: AsyncClient) -> None:
    owner = await creator(client)
    await listed_quiz(client, owner, "Ends tomorrow", {"ends_at": iso(timedelta(days=1))})

    live = (await client.get(ARENA, params={"status": "live"})).json()["data"]["items"]
    assert [quiz["status"] for quiz in live] == ["live"]
    assert (await client.get(f"{ARENA}/stats")).json()["data"]["live"] == 1


async def test_cards_never_contain_questions(client: AsyncClient) -> None:
    owner = await creator(client)
    await listed_quiz(client, owner, "Secret answers")

    res = await client.get(ARENA)
    card = res.json()["data"]["items"][0]
    assert card["question_count"] == 1
    assert card["author"] == {"name": "owner", "username": "owner"}
    assert "correct_answers" not in res.text


async def test_enroll_save_and_viewer_flags(client: AsyncClient) -> None:
    owner = await creator(client)
    quiz = await listed_quiz(client, owner, "Upcoming", {"starts_at": iso(timedelta(days=1))})
    player = await signed_in(client, "player")

    for _ in range(2):
        res = await client.post(f"{ARENA}/{quiz['id']}/enroll", headers=player)
        assert res.status_code == 200
        await client.post(f"{ARENA}/{quiz['id']}/save", headers=player)

    card = (await client.get(ARENA, headers=player)).json()["data"]["items"][0]
    assert card["enrolled"] == 1
    assert card["is_enrolled"] is True
    assert card["is_saved"] is True

    anonymous = (await client.get(ARENA)).json()["data"]["items"][0]
    assert anonymous["is_enrolled"] is False

    saved = (await client.get(f"{ARENA}/saved", headers=player)).json()["data"]
    assert [item["id"] for item in saved] == [quiz["id"]]


async def test_unenroll_and_unsave_count_down_once(client: AsyncClient) -> None:
    owner = await creator(client)
    quiz = await listed_quiz(client, owner, "Upcoming", {"starts_at": iso(timedelta(days=1))})
    player = await signed_in(client, "player")
    await client.post(f"{ARENA}/{quiz['id']}/enroll", headers=player)
    await client.post(f"{ARENA}/{quiz['id']}/save", headers=player)

    for _ in range(2):
        await client.delete(f"{ARENA}/{quiz['id']}/enroll", headers=player)
        await client.delete(f"{ARENA}/{quiz['id']}/save", headers=player)

    stored = await get_db()[COL.quizzes].find_one({"_id": ObjectId(quiz["id"])})
    assert stored is not None
    assert stored["enrolled_count"] == 0
    assert stored["stats"]["saves"] == 0
    assert (await client.get(f"{ARENA}/saved", headers=player)).json()["data"] == []


async def test_enroll_only_in_upcoming_quizzes(client: AsyncClient) -> None:
    owner = await creator(client)
    quiz = await listed_quiz(client, owner, "Open now")
    player = await signed_in(client, "player")

    res = await client.post(f"{ARENA}/{quiz['id']}/enroll", headers=player)
    assert res.status_code == 400


async def test_unlisted_quizzes_cannot_be_saved(client: AsyncClient) -> None:
    owner = await creator(client)
    quiz = await create_quiz(client, owner)
    player = await signed_in(client, "player")

    assert (await client.post(f"{ARENA}/{quiz['id']}/save", headers=player)).status_code == 404
    assert (await client.post(f"{ARENA}/{quiz['id']}/save")).status_code == 401


async def test_rating_needs_a_finished_attempt_and_replaces_old_rating(client: AsyncClient) -> None:
    owner = await creator(client)
    quiz = await listed_quiz(client, owner, "Rate me")
    player = await signed_in(client, "player")

    early = await client.post(f"{ARENA}/{quiz['id']}/rating", json={"value": 5}, headers=player)
    assert early.status_code == 403

    await finish_quiz(client, quiz["id"], player)
    await client.post(f"{ARENA}/{quiz['id']}/rating", json={"value": 5}, headers=player)
    await client.post(f"{ARENA}/{quiz['id']}/rating", json={"value": 3}, headers=player)

    card = (await client.get(ARENA)).json()["data"]["items"][0]
    assert card["rating"] == 3.0

    for value in (0, 6):
        res = await client.post(
            f"{ARENA}/{quiz['id']}/rating", json={"value": value}, headers=player
        )
        assert res.status_code == 422


async def test_two_first_ratings_at_once_count_once(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await creator(client)
    quiz = await listed_quiz(client, owner, "Rate me twice")
    player = await signed_in(client, "player")
    await finish_quiz(client, quiz["id"], player)

    real_save = arena.save_rating
    raced = False

    async def save_after_a_rival(user_id: ObjectId, quiz_id: ObjectId, value: int) -> Any:
        nonlocal raced
        if not raced:
            raced = True
            user = await get_db()[COL.users].find_one({"_id": user_id})
            assert user is not None
            await arena.rate(user, quiz_id, 4)
            raise DuplicateKeyError("E11000 duplicate key")
        return await real_save(user_id, quiz_id, value)

    monkeypatch.setattr(arena, "save_rating", save_after_a_rival)
    res = await client.post(f"{ARENA}/{quiz['id']}/rating", json={"value": 2}, headers=player)
    assert res.status_code == 200
    stored = await get_db()[COL.quizzes].find_one({"_id": ObjectId(quiz["id"])})
    assert stored is not None
    assert stored["rating"] == {"sum": 2, "count": 1}


async def test_cursor_with_the_wrong_type_is_400(client: AsyncClient) -> None:
    evil = base64.urlsafe_b64encode(
        json.dumps({"v": {"$gt": 0}, "id": "6734f1c2a9b8e7d6c5b4a321"}).encode()
    ).decode()
    for sort in ("newest", "popular"):
        res = await client.get(ARENA, params={"cursor": evil, "sort": sort})
        assert res.status_code == 400


async def test_unpublishing_removes_the_arena_listing(client: AsyncClient) -> None:
    owner = await creator(client)
    quiz = await listed_quiz(client, owner, "Was listed")
    url = f"{QUIZZES}/{quiz['id']}"

    await client.post(f"{url}/unpublish", headers=owner)
    await client.post(f"{url}/publish", headers=owner)
    assert await titles(client) == []


async def test_going_unlisted_removes_the_arena_listing(client: AsyncClient) -> None:
    owner = await creator(client)
    quiz = await listed_quiz(client, owner, "Was listed")
    url = f"{QUIZZES}/{quiz['id']}"

    res = await client.patch(f"{url}/settings", json={"visibility": "unlisted"}, headers=owner)
    assert res.json()["data"]["arena_listed"] is False
    assert await titles(client) == []


async def test_deleted_account_leaves_the_arena(client: AsyncClient) -> None:
    owner = await creator(client)
    await listed_quiz(client, owner, "Owner leaves")

    body = {"confirm_email": "owner@example.com", "password": PASSWORD}
    await client.request("DELETE", "/api/v1/users/me", json=body, headers=owner)
    assert await titles(client) == []


async def test_deleting_a_quiz_removes_its_links(client: AsyncClient) -> None:
    owner = await creator(client)
    quiz = await listed_quiz(client, owner, "Upcoming", {"starts_at": iso(timedelta(days=1))})
    player = await signed_in(client, "player")
    await client.post(f"{ARENA}/{quiz['id']}/enroll", headers=player)
    await client.post(f"{ARENA}/{quiz['id']}/save", headers=player)

    await client.delete(f"{QUIZZES}/{quiz['id']}", headers=owner)
    for collection in (COL.enrollments, COL.saved_quizzes, COL.ratings):
        assert await get_db()[collection].count_documents({}) == 0
