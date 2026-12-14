from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from bson import ObjectId
from httpx import AsyncClient

from app.core.collections import COL
from app.core.db import get_db
from app.services.quizzes import update_if_unchanged
from app.utils.exceptions import ConflictError
from tests.helpers import PASSWORD, last_email_code, signed_in
from tests.test_quizzes import QUIZZES, create_quiz, mcq

PLAY = "/api/v1/play"


async def verify_email(client: AsyncClient, username: str = "nilay") -> None:
    body = {"email": f"{username}@example.com", "code": last_email_code()}
    res = await client.post("/api/v1/auth/verify-email", json=body)
    assert res.status_code == 200, res.text


async def published_quiz(client: AsyncClient, headers: dict[str, str], **settings: Any) -> str:
    quiz = await create_quiz(client, headers)
    url = f"{QUIZZES}/{quiz['id']}"
    if settings:
        await client.patch(f"{url}/settings", json=settings, headers=headers)
    res = await client.post(f"{url}/publish", headers=headers)
    assert res.status_code == 200, res.text
    return quiz["id"]


async def share_link(client: AsyncClient, headers: dict[str, str], quiz_id: str) -> dict:
    res = await client.post(f"{QUIZZES}/{quiz_id}/share-links", json={}, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()["data"]


async def test_publish_needs_a_verified_email_and_a_complete_quiz(client: AsyncClient) -> None:
    headers = await signed_in(client)
    broken = {**mcq(), "correct_answers": ["a", "b"]}
    quiz = await create_quiz(client, headers, questions=[broken])
    url = f"{QUIZZES}/{quiz['id']}"

    unverified = await client.post(f"{url}/publish", headers=headers)
    assert unverified.status_code == 403

    await verify_email(client)
    incomplete = await client.post(f"{url}/publish", headers=headers)
    assert incomplete.status_code == 400
    assert incomplete.json()["details"]["problems"] == [
        "Question 1: mark exactly one correct option"
    ]

    await client.put(url, json={"title": "Fixed", "questions": [mcq()]}, headers=headers)
    published = await client.post(f"{url}/publish", headers=headers)
    assert published.json()["data"]["status"] == "published"
    assert published.json()["message"] == "Quiz published"

    again = await client.post(f"{url}/publish", headers=headers)
    assert again.status_code == 400


async def test_empty_quiz_cannot_be_published(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    quiz = await create_quiz(client, headers, questions=[])

    res = await client.post(f"{QUIZZES}/{quiz['id']}/publish", headers=headers)
    assert res.json()["details"]["problems"] == ["Add at least one question"]


async def test_published_quiz_must_stay_complete(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    quiz_id = await published_quiz(client, headers)
    url = f"{QUIZZES}/{quiz_id}"

    breaking = await client.put(url, json={"title": "x", "questions": []}, headers=headers)
    assert breaking.status_code == 400
    fine = await client.put(
        url, json={"title": "Still fine", "questions": [mcq()]}, headers=headers
    )
    assert fine.status_code == 200


async def test_unknown_status_action_is_422(client: AsyncClient) -> None:
    headers = await signed_in(client)
    quiz = await create_quiz(client, headers)
    res = await client.post(f"{QUIZZES}/{quiz['id']}/delete-everything", headers=headers)
    assert res.status_code == 422


async def test_settings_replace_sent_sections_only(client: AsyncClient) -> None:
    headers = await signed_in(client)
    quiz = await create_quiz(client, headers)
    url = f"{QUIZZES}/{quiz['id']}/settings"

    first = {"category": "Maths", "settings": {"passing_score": 80}}
    res = await client.patch(url, json=first, headers=headers)
    data = res.json()["data"]
    assert data["category"] == "Maths"
    assert data["settings"]["passing_score"] == 80
    assert data["settings"]["max_attempts"] == 3

    res = await client.patch(url, json={"difficulty": "hard"}, headers=headers)
    data = res.json()["data"]
    assert data["difficulty"] == "hard"
    assert data["category"] == "Maths"
    assert data["settings"]["passing_score"] == 80


async def test_schedule_rules(client: AsyncClient) -> None:
    headers = await signed_in(client)
    quiz = await create_quiz(client, headers)
    url = f"{QUIZZES}/{quiz['id']}/settings"

    backwards = {"starts_at": "2026-12-02T10:00:00Z", "ends_at": "2026-12-01T10:00:00Z"}
    res = await client.patch(url, json={"schedule": backwards}, headers=headers)
    assert res.status_code == 422

    no_timezone = {"starts_at": "2026-12-01T10:00:00Z", "ends_at": "2026-12-02T10:00:00"}
    res = await client.patch(url, json={"schedule": no_timezone}, headers=headers)
    assert res.status_code == 422

    good = {"starts_at": "2026-12-01T10:00:00+05:30", "ends_at": None}
    res = await client.patch(url, json={"schedule": good}, headers=headers)
    assert res.json()["data"]["schedule"]["ends_at"] is None


async def test_share_link_opens_an_unlisted_quiz(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    quiz_id = await published_quiz(client, headers)
    url = f"{QUIZZES}/{quiz_id}"

    private = await client.post(f"{url}/share-links", json={"expires_in": "1h"}, headers=headers)
    assert private.status_code == 400

    await client.patch(f"{url}/settings", json={"visibility": "unlisted"}, headers=headers)
    link = await share_link(client, headers, quiz_id)
    assert link["url"].endswith(f"/play/{link['token']}")

    assert (await client.get(f"{PLAY}/quizzes/{quiz_id}")).status_code == 404
    opened = await client.get(f"{PLAY}/share/{link['token']}")
    assert opened.status_code == 200
    player_view = opened.json()["data"]
    assert player_view["question_count"] == 1
    assert "questions" not in player_view
    assert "correct_answers" not in opened.text

    with_link = await client.get(f"{PLAY}/quizzes/{quiz_id}", params={"share": link["token"]})
    assert with_link.status_code == 200

    links = (await client.get(f"{url}/share-links", headers=headers)).json()["data"]
    assert [item["id"] for item in links] == [link["id"]]

    deleted = await client.delete(f"{url}/share-links/{link['id']}", headers=headers)
    assert deleted.status_code == 200
    assert (await client.get(f"{PLAY}/share/{link['token']}")).status_code == 404


async def test_draft_quiz_cannot_be_shared(client: AsyncClient) -> None:
    headers = await signed_in(client)
    quiz = await create_quiz(client, headers)
    res = await client.post(f"{QUIZZES}/{quiz['id']}/share-links", json={}, headers=headers)
    assert res.status_code == 400


async def test_expired_link_is_404(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    quiz_id = await published_quiz(client, headers, visibility="unlisted")
    link = await share_link(client, headers, quiz_id)

    an_hour_ago = datetime.now(UTC) - timedelta(hours=1)
    await get_db()[COL.share_links].update_one(
        {"_id": ObjectId(link["id"])}, {"$set": {"expires_at": an_hour_ago}}
    )
    assert (await client.get(f"{PLAY}/share/{link['token']}")).status_code == 404


async def test_link_of_one_quiz_does_not_open_another(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    first = await published_quiz(client, headers, visibility="unlisted")
    second = await published_quiz(client, headers, visibility="unlisted")
    link = await share_link(client, headers, first)

    res = await client.get(f"{PLAY}/quizzes/{second}", params={"share": link["token"]})
    assert res.status_code == 404


async def test_someone_elses_share_links_are_404(client: AsyncClient) -> None:
    alice = await signed_in(client, "alice")
    await verify_email(client, "alice")
    quiz_id = await published_quiz(client, alice, visibility="unlisted")
    link = await share_link(client, alice, quiz_id)
    bob = await signed_in(client, "bob")
    url = f"{QUIZZES}/{quiz_id}/share-links"

    assert (await client.get(url, headers=bob)).status_code == 404
    assert (await client.post(url, json={}, headers=bob)).status_code == 404
    assert (await client.delete(f"{url}/{link['id']}", headers=bob)).status_code == 404
    assert (await client.post(f"{QUIZZES}/{quiz_id}/archive", headers=bob)).status_code == 404


async def test_going_offline_or_private_kills_share_links(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    quiz_id = await published_quiz(client, headers, visibility="unlisted")
    url = f"{QUIZZES}/{quiz_id}"

    link = await share_link(client, headers, quiz_id)
    await client.post(f"{url}/unpublish", headers=headers)
    await client.post(f"{url}/publish", headers=headers)
    assert (await client.get(f"{PLAY}/share/{link['token']}")).status_code == 404

    link = await share_link(client, headers, quiz_id)
    await client.patch(f"{url}/settings", json={"visibility": "private"}, headers=headers)
    assert (await client.get(f"{PLAY}/share/{link['token']}")).status_code == 404


async def test_archived_quiz_is_frozen_until_restored(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    quiz_id = await published_quiz(client, headers, visibility="public")
    url = f"{QUIZZES}/{quiz_id}"

    archived = await client.post(f"{url}/archive", headers=headers)
    assert archived.json()["message"] == "Quiz archived"
    edit = await client.put(url, json={"title": "x", "questions": [mcq()]}, headers=headers)
    assert edit.status_code == 400
    settings = await client.patch(f"{url}/settings", json={"category": "x"}, headers=headers)
    assert settings.status_code == 400
    assert (await client.get(f"{PLAY}/quizzes/{quiz_id}")).status_code == 404

    restored = await client.post(f"{url}/restore", headers=headers)
    assert restored.json()["data"]["status"] == "draft"
    assert (await client.post(f"{url}/restore", headers=headers)).status_code == 400


async def test_public_quiz_opens_by_id_and_counts_views(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    quiz_id = await published_quiz(client, headers, visibility="public")

    res = await client.get(f"{PLAY}/quizzes/{quiz_id}")
    assert res.json()["data"]["author_name"] == "nilay"
    quiz = (await client.get(f"{QUIZZES}/{quiz_id}", headers=headers)).json()["data"]
    assert quiz["stats"]["views"] == 1


async def test_private_and_draft_quizzes_are_404_for_players(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    private_id = await published_quiz(client, headers)
    draft = await create_quiz(client, headers)

    assert (await client.get(f"{PLAY}/quizzes/{private_id}")).status_code == 404
    assert (await client.get(f"{PLAY}/quizzes/{draft['id']}")).status_code == 404
    assert (await client.get(f"{PLAY}/quizzes/not-an-id")).status_code == 404


async def test_duplicate_keeps_settings_but_is_a_private_draft(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    quiz_id = await published_quiz(
        client, headers, visibility="public", category="Maths", settings={"passing_score": 90}
    )

    res = await client.post(f"{QUIZZES}/{quiz_id}/duplicate", headers=headers)
    copy = res.json()["data"]
    assert copy["status"] == "draft"
    assert copy["visibility"] == "private"
    assert copy["category"] == "Maths"
    assert copy["settings"]["passing_score"] == 90
    assert copy["stats"]["views"] == 0


async def test_deleting_a_quiz_removes_its_share_links(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    quiz_id = await published_quiz(client, headers, visibility="unlisted")
    await share_link(client, headers, quiz_id)

    await client.delete(f"{QUIZZES}/{quiz_id}", headers=headers)
    assert await get_db()[COL.share_links].count_documents({}) == 0


async def test_deleting_the_account_takes_quizzes_offline(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await verify_email(client)
    quiz_id = await published_quiz(client, headers, visibility="unlisted")
    link = await share_link(client, headers, quiz_id)

    body = {"confirm_email": "nilay@example.com", "password": PASSWORD}
    res = await client.request("DELETE", "/api/v1/users/me", json=body, headers=headers)
    assert res.status_code == 200

    quiz = await get_db()[COL.quizzes].find_one({"_id": ObjectId(quiz_id)})
    assert quiz is not None
    assert quiz["status"] == "archived"
    assert (await client.get(f"{PLAY}/share/{link['token']}")).status_code == 404


async def test_save_fails_if_the_status_changed_meanwhile(client: AsyncClient) -> None:
    headers = await signed_in(client)
    quiz = await create_quiz(client, headers)
    stale = await get_db()[COL.quizzes].find_one({"_id": ObjectId(quiz["id"])})
    assert stale is not None

    await get_db()[COL.quizzes].update_one({"_id": stale["_id"]}, {"$set": {"status": "published"}})
    with pytest.raises(ConflictError):
        await update_if_unchanged(stale, {"title": "From an old tab"})


async def test_quiz_saved_without_settings_gets_the_defaults(client: AsyncClient) -> None:
    headers = await signed_in(client)
    quiz = await create_quiz(client, headers)
    await get_db()[COL.quizzes].update_one(
        {"_id": ObjectId(quiz["id"])}, {"$unset": {"settings": "", "schedule": ""}}
    )

    res = await client.get(f"{QUIZZES}/{quiz['id']}", headers=headers)
    assert res.status_code == 200
    assert res.json()["data"]["settings"]["passing_score"] == 60
