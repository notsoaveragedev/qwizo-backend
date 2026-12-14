from typing import Any

from httpx import AsyncClient

from app.core.collections import COL
from app.core.db import get_db
from app.integrations import storage
from tests.helpers import signed_in

QUIZZES = "/api/v1/quizzes"


def mcq(text: str = "2 + 2 = ?") -> dict[str, Any]:
    return {
        "type": "mcq",
        "text": text,
        "options": [{"id": "a", "text": "3"}, {"id": "b", "text": "4"}],
        "correct_answers": ["b"],
    }


async def create_quiz(client: AsyncClient, headers: dict[str, str], **extra: Any) -> dict:
    body = {"title": "Maths basics", "questions": [mcq()], **extra}
    res = await client.post(QUIZZES, json=body, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()["data"]


async def media_url(username: str, name: str = "cat.png") -> str:
    user = await get_db()[COL.users].find_one({"username": username})
    assert user is not None
    return storage.public_url(f"media/{user['_id']}/{name}")


async def test_create_and_get(client: AsyncClient) -> None:
    headers = await signed_in(client)
    quiz = await create_quiz(client, headers)

    assert quiz["status"] == "draft"
    assert quiz["visibility"] == "private"
    assert quiz["stats"] == {"attempts": 0, "avg_score": 0, "views": 0, "saves": 0}
    assert quiz["questions"][0]["id"]
    res = await client.get(f"{QUIZZES}/{quiz['id']}", headers=headers)
    assert res.json()["data"]["title"] == "Maths basics"


async def test_client_cannot_choose_owner_or_status(client: AsyncClient) -> None:
    headers = await signed_in(client)
    quiz = await create_quiz(client, headers, status="published", owner_id="x")
    assert quiz["status"] == "draft"


async def test_someone_elses_quiz_is_404(client: AsyncClient) -> None:
    alice = await signed_in(client, "alice")
    quiz = await create_quiz(client, alice)
    url = f"{QUIZZES}/{quiz['id']}"
    bob = await signed_in(client, "bob")

    assert (await client.get(url, headers=bob)).status_code == 404
    assert (await client.put(url, json={"title": "Mine"}, headers=bob)).status_code == 404
    assert (await client.post(f"{url}/duplicate", headers=bob)).status_code == 404
    assert (await client.delete(url, headers=bob)).status_code == 404
    assert (await client.get(f"{QUIZZES}/not-an-id", headers=bob)).status_code == 404
    assert (await client.get(url, headers=alice)).json()["data"]["title"] == "Maths basics"


async def test_list_paginates_filters_and_searches(client: AsyncClient) -> None:
    headers = await signed_in(client)
    for i in range(3):
        await create_quiz(client, headers, title=f"History {i}")
    await create_quiz(client, headers, title="Science (hard)")

    page = (await client.get(QUIZZES, params={"page_size": 2}, headers=headers)).json()["data"]
    assert page["total"] == 4
    assert [q["title"] for q in page["items"]] == ["Science (hard)", "History 2"]
    assert page["items"][0]["question_count"] == 1

    second = await client.get(QUIZZES, params={"page": 2, "page_size": 2}, headers=headers)
    assert [q["title"] for q in second.json()["data"]["items"]] == ["History 1", "History 0"]

    found = await client.get(QUIZZES, params={"search": "(hard"}, headers=headers)
    assert [q["title"] for q in found.json()["data"]["items"]] == ["Science (hard)"]

    drafts = await client.get(QUIZZES, params={"status": "draft"}, headers=headers)
    assert drafts.json()["data"]["total"] == 4

    too_big = await client.get(QUIZZES, params={"page_size": 500}, headers=headers)
    assert too_big.status_code == 422
    bad_status = await client.get(QUIZZES, params={"status": "deleted"}, headers=headers)
    assert bad_status.status_code == 422


async def test_list_shows_only_my_quizzes(client: AsyncClient) -> None:
    alice = await signed_in(client, "alice")
    await create_quiz(client, alice)
    bob = await signed_in(client, "bob")

    page = (await client.get(QUIZZES, headers=bob)).json()["data"]
    assert page["total"] == 0
    assert page["items"] == []


async def test_replace_duplicate_delete_and_stats(client: AsyncClient) -> None:
    headers = await signed_in(client)
    quiz = await create_quiz(client, headers)
    url = f"{QUIZZES}/{quiz['id']}"

    saved = await client.put(url, json={"title": "New", "questions": []}, headers=headers)
    assert saved.status_code == 200
    assert saved.json()["data"]["title"] == "New"
    assert saved.json()["data"]["questions"] == []

    copy = await client.post(f"{url}/duplicate", headers=headers)
    assert copy.status_code == 201
    assert copy.json()["data"]["title"] == "New (copy)"

    stats = (await client.get(f"{QUIZZES}/stats", headers=headers)).json()["data"]
    assert stats["total"] == 2
    assert stats["drafts"] == 2
    assert stats["published"] == 0

    assert (await client.delete(url, headers=headers)).status_code == 200
    assert (await client.get(url, headers=headers)).status_code == 404


async def test_duplicate_gives_questions_new_ids(client: AsyncClient) -> None:
    headers = await signed_in(client)
    quiz = await create_quiz(client, headers)

    res = await client.post(f"{QUIZZES}/{quiz['id']}/duplicate", headers=headers)
    copy = res.json()["data"]
    assert copy["questions"][0]["id"] != quiz["questions"][0]["id"]
    assert copy["questions"][0]["text"] == quiz["questions"][0]["text"]


async def test_stats_with_no_quizzes_are_zero(client: AsyncClient) -> None:
    headers = await signed_in(client)
    stats = (await client.get(f"{QUIZZES}/stats", headers=headers)).json()["data"]
    assert stats == {
        "total": 0,
        "published": 0,
        "drafts": 0,
        "total_attempts": 0,
        "total_views": 0,
        "total_saves": 0,
    }


async def test_duplicate_ids_are_422_on_save(client: AsyncClient) -> None:
    headers = await signed_in(client)
    two_same = [{**mcq(), "id": "q1"}, {**mcq("3 + 3 = ?"), "id": "q1"}]
    res = await client.post(QUIZZES, json={"title": "x", "questions": two_same}, headers=headers)
    assert res.status_code == 422

    same_option = {**mcq(), "options": [{"id": "a", "text": "1"}, {"id": "a", "text": "2"}]}
    res = await client.post(
        QUIZZES, json={"title": "x", "questions": [same_option]}, headers=headers
    )
    assert res.status_code == 422


async def test_question_image_from_my_media_folder_is_saved(client: AsyncClient) -> None:
    headers = await signed_in(client)
    image = await media_url("nilay")

    quiz = await create_quiz(client, headers, questions=[{**mcq(), "image_url": image}])
    assert quiz["questions"][0]["image_url"] == image


async def test_question_image_from_elsewhere_is_400(client: AsyncClient) -> None:
    await signed_in(client, "alice")
    alices_image = await media_url("alice")
    bob = await signed_in(client, "bob")

    for image in (alices_image, "https://evil.example.com/cat.png"):
        body = {"title": "x", "questions": [{**mcq(), "image_url": image}]}
        res = await client.post(QUIZZES, json=body, headers=bob)
        assert res.status_code == 400


async def test_quizzes_need_login(client: AsyncClient) -> None:
    assert (await client.get(QUIZZES)).status_code == 401
    assert (await client.post(QUIZZES, json={"title": "x"})).status_code == 401
