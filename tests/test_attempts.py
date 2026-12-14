from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from httpx import AsyncClient

from app.core.collections import COL
from app.core.db import get_db
from app.integrations import storage
from tests.helpers import signed_in
from tests.test_publish_share import share_link, verify_email
from tests.test_quizzes import QUIZZES, create_quiz, mcq

ATTEMPTS = "/api/v1/attempts"


def descriptive() -> dict[str, Any]:
    return {"type": "descriptive", "text": "Explain photosynthesis", "points": 4}


def short_answer() -> dict[str, Any]:
    return {"type": "short-answer", "text": "Capital of France?", "correct_answers": ["Paris"]}


async def published(
    client: AsyncClient, questions: list[dict], visibility: str = "public", **settings: Any
) -> tuple[dict, dict[str, str]]:
    owner = await signed_in(client, "owner")
    await verify_email(client, "owner")
    quiz = await create_quiz(client, owner, questions=questions)
    url = f"{QUIZZES}/{quiz['id']}"
    body = {"visibility": visibility, "settings": settings}
    await client.patch(f"{url}/settings", json=body, headers=owner)
    assert (await client.post(f"{url}/publish", headers=owner)).status_code == 200
    return quiz, owner


async def start(client: AsyncClient, quiz_id: str, headers: dict | None = None, **body: Any):
    return await client.post(f"/api/v1/play/quizzes/{quiz_id}/attempts", json=body, headers=headers)


async def started(client: AsyncClient, quiz_id: str, headers: dict | None = None, **body: Any):
    res = await start(client, quiz_id, headers, **body)
    assert res.status_code == 201, res.text
    return res.json()["data"]


async def answer(client: AsyncClient, attempt_id: str, answers: dict, headers: dict):
    return await client.patch(
        f"{ATTEMPTS}/{attempt_id}/answers", json={"answers": answers}, headers=headers
    )


async def submit(client: AsyncClient, attempt_id: str, headers: dict) -> dict:
    res = await client.post(f"{ATTEMPTS}/{attempt_id}/submit", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["data"]


async def move_back_in_time(attempt_id: str, minutes: int, limit_minutes: int) -> None:
    started_at = datetime.now(UTC) - timedelta(minutes=minutes)
    await get_db()[COL.attempts].update_one(
        {"_id": ObjectId(attempt_id)},
        {
            "$set": {
                "started_at": started_at,
                "deadline_at": started_at + timedelta(minutes=limit_minutes),
            }
        },
    )


async def test_player_never_sees_answers_and_the_server_scores(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq(), short_answer()])
    player = await signed_in(client, "player")

    attempt = await started(client, quiz["id"], player)
    assert "correct_answers" not in str(attempt)
    assert "explanation" not in str(attempt)
    first, second = (q["id"] for q in quiz["questions"])

    saved = await answer(client, attempt["id"], {first: ["b"], second: ["  paris "]}, player)
    assert saved.status_code == 200

    result = await submit(client, attempt["id"], player)
    assert result["percentage"] == 100.0
    assert result["correct"] == 2
    assert result["passed"] is True
    assert result["review"] is None


async def test_wrong_answers_score_zero(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq(), short_answer()], passing_score=50)
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)
    first, second = (q["id"] for q in quiz["questions"])

    await answer(client, attempt["id"], {first: ["a"], second: ["London"]}, player)
    result = await submit(client, attempt["id"], player)
    assert result["percentage"] == 0.0
    assert result["wrong"] == 2
    assert result["passed"] is False


async def test_autosave_keeps_earlier_answers(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq(), short_answer()])
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)
    first, second = (q["id"] for q in quiz["questions"])

    await answer(client, attempt["id"], {first: ["b"]}, player)
    await answer(client, attempt["id"], {second: ["Paris"]}, player)
    res = await client.get(f"{ATTEMPTS}/{attempt['id']}", headers=player)
    assert res.json()["data"]["answers"] == {first: ["b"], second: ["Paris"]}


async def test_guest_plays_with_the_attempt_token(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()])

    no_name = await start(client, quiz["id"])
    assert no_name.status_code == 400

    attempt = await started(client, quiz["id"], guest_name="Asha")
    token = attempt["attempt_token"]
    url = f"{ATTEMPTS}/{attempt['id']}"

    assert (await client.get(url)).status_code == 404
    assert (await client.get(url, headers={"X-Attempt-Token": "wrong"})).status_code == 404
    reread = await client.get(url, headers={"X-Attempt-Token": token})
    assert reread.status_code == 200
    assert reread.json()["data"]["attempt_token"] is None

    result = await submit(client, attempt["id"], {"X-Attempt-Token": token})
    assert result["review"] is None


async def test_another_player_cannot_see_my_attempt(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()])
    alice = await signed_in(client, "alice")
    bob = await signed_in(client, "bob")
    attempt = await started(client, quiz["id"], alice)
    url = f"{ATTEMPTS}/{attempt['id']}"

    assert (await client.get(url, headers=bob)).status_code == 404
    assert (await client.post(f"{url}/submit", headers=bob)).status_code == 404
    assert (await answer(client, attempt["id"], {}, bob)).status_code == 404


async def test_unlisted_quiz_needs_its_share_link(client: AsyncClient) -> None:
    quiz, owner = await published(client, [mcq()], visibility="unlisted")
    player = await signed_in(client, "player")

    assert (await start(client, quiz["id"], player)).status_code == 404
    link = await share_link(client, owner, quiz["id"])
    res = await start(client, quiz["id"], player, share_token=link["token"])
    assert res.status_code == 201


async def test_drafts_cannot_be_played(client: AsyncClient) -> None:
    owner = await signed_in(client, "owner")
    quiz = await create_quiz(client, owner)
    assert (await start(client, quiz["id"], guest_name="Asha")).status_code == 404


async def test_schedule_is_enforced(client: AsyncClient) -> None:
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    quiz, owner = await published(client, [mcq()])
    url = f"{QUIZZES}/{quiz['id']}/settings"

    await client.patch(url, json={"schedule": {"starts_at": tomorrow}}, headers=owner)
    early = await start(client, quiz["id"], guest_name="Asha")
    assert early.status_code == 403
    assert early.json()["message"] == "This quiz hasn't started yet"

    yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    ended = {"starts_at": None, "ends_at": yesterday}
    await client.patch(url, json={"schedule": ended}, headers=owner)
    late = await start(client, quiz["id"], guest_name="Asha")
    assert late.json()["message"] == "This quiz has ended"


async def test_attempt_limits(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()], max_attempts=1)
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)
    await submit(client, attempt["id"], player)

    again = await start(client, quiz["id"], player)
    assert again.status_code == 403


async def test_no_retake_means_one_attempt(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()], allow_retake=False)
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)
    await submit(client, attempt["id"], player)

    again = await start(client, quiz["id"], player)
    assert again.json()["message"] == "This quiz can only be taken once"


async def test_starting_twice_continues_the_same_attempt(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()], max_attempts=1)
    player = await signed_in(client, "player")

    first = await started(client, quiz["id"], player)
    second = await started(client, quiz["id"], player)
    assert first["id"] == second["id"]


async def test_starts_are_limited_per_ip(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()])
    for _ in range(10):
        await started(client, quiz["id"], guest_name="Asha")

    res = await start(client, quiz["id"], guest_name="Asha")
    assert res.status_code == 429


async def test_answers_after_submit_are_rejected(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()])
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)
    await submit(client, attempt["id"], player)

    late = await answer(client, attempt["id"], {}, player)
    assert late.status_code == 400


async def test_bad_answers_are_400(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq(), short_answer()])
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)
    first, second = (q["id"] for q in quiz["questions"])

    for answers in (
        {first: ["zzz"]},
        {first: ["a", "b"]},
        {"nope": ["a"]},
        {second: ["one", "two"]},
        {second: ["x" * 201]},
    ):
        res = await answer(client, attempt["id"], answers, player)
        assert res.status_code == 400, answers


async def test_last_attempt_reveals_the_key(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()], max_attempts=1)
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)

    result = await submit(client, attempt["id"], player)
    review = result["review"][0]
    assert review["is_correct"] is False
    assert review["correct_answers"] == ["b"]

    again = await client.get(f"{ATTEMPTS}/{attempt['id']}/result", headers=player)
    assert again.json()["data"]["review"][0]["correct_answers"] == ["b"]


async def test_result_needs_a_submitted_attempt(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()])
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)

    res = await client.get(f"{ATTEMPTS}/{attempt['id']}/result", headers=player)
    assert res.status_code == 400


async def test_hidden_answers_and_creator_grading(client: AsyncClient) -> None:
    quiz, owner = await published(client, [mcq(), descriptive()], show_answers=False)
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)
    first, essay = (q["id"] for q in quiz["questions"])
    await answer(client, attempt["id"], {first: ["b"], essay: ["Plants make sugar"]}, player)

    result = await submit(client, attempt["id"], player)
    assert result["review"] is None
    assert result["pending_review"] == 1
    assert result["percentage"] == 20.0

    waiting = await client.get(
        f"{QUIZZES}/{quiz['id']}/attempts", params={"needs_review": True}, headers=owner
    )
    assert waiting.json()["data"]["total"] == 1
    assert waiting.json()["data"]["items"][0]["player_name"] == "player"

    graded = await client.post(
        f"{QUIZZES}/{quiz['id']}/attempts/{attempt['id']}/grade",
        json={"question_id": essay, "points": 4},
        headers=owner,
    )
    assert graded.json()["data"]["percentage"] == 100.0
    assert graded.json()["data"]["pending_review"] == 0
    stats = (await client.get(f"{QUIZZES}/{quiz['id']}", headers=owner)).json()["data"]["stats"]
    assert stats == {"attempts": 1, "avg_score": 100.0, "views": 0, "saves": 0}


async def test_grading_rules(client: AsyncClient) -> None:
    quiz, owner = await published(client, [mcq(), descriptive()])
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)
    first, essay = (q["id"] for q in quiz["questions"])
    url = f"{QUIZZES}/{quiz['id']}/attempts/{attempt['id']}/grade"

    not_submitted = await client.post(url, json={"question_id": essay, "points": 1}, headers=owner)
    assert not_submitted.status_code == 404
    await submit(client, attempt["id"], player)

    too_many = await client.post(url, json={"question_id": essay, "points": 5}, headers=owner)
    assert too_many.status_code == 400
    not_essay = await client.post(url, json={"question_id": first, "points": 1}, headers=owner)
    assert not_essay.status_code == 400
    by_player = await client.post(url, json={"question_id": essay, "points": 4}, headers=player)
    assert by_player.status_code == 404


async def test_average_score_across_players(client: AsyncClient) -> None:
    quiz, owner = await published(client, [mcq()])
    question_id = quiz["questions"][0]["id"]
    for name, choice in (("right", "b"), ("wrong", "a")):
        attempt = await started(client, quiz["id"], guest_name=name)
        token = {"X-Attempt-Token": attempt["attempt_token"]}
        await answer(client, attempt["id"], {question_id: [choice]}, token)
        await submit(client, attempt["id"], token)

    stats = (await client.get(f"{QUIZZES}/{quiz['id']}", headers=owner)).json()["data"]["stats"]
    assert stats["attempts"] == 2
    assert stats["avg_score"] == 50.0


async def test_editing_the_quiz_does_not_break_a_running_attempt(client: AsyncClient) -> None:
    quiz, owner = await published(client, [mcq(), mcq("1 + 1 = ?")])
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)

    await client.put(
        f"{QUIZZES}/{quiz['id']}",
        json={"title": "Changed", "questions": [mcq("New")]},
        headers=owner,
    )
    res = await client.get(f"{ATTEMPTS}/{attempt['id']}", headers=player)
    assert len(res.json()["data"]["questions"]) == 2


async def test_double_submit_counts_once(client: AsyncClient) -> None:
    quiz, owner = await published(client, [mcq()])
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)

    for _ in range(2):
        await submit(client, attempt["id"], player)
    stats = (await client.get(f"{QUIZZES}/{quiz['id']}", headers=owner)).json()["data"]["stats"]
    assert stats["attempts"] == 1


async def test_time_up_submits_on_the_next_read(client: AsyncClient) -> None:
    time_limit = {"enabled": True, "total_minutes": 5}
    quiz, _ = await published(client, [mcq()], time_limit=time_limit)
    player = await signed_in(client, "player")
    attempt = await started(client, quiz["id"], player)
    assert attempt["deadline_at"] is not None

    await move_back_in_time(attempt["id"], minutes=10, limit_minutes=5)
    res = await client.get(f"{ATTEMPTS}/{attempt['id']}", headers=player)
    assert res.json()["data"]["status"] == "submitted"
    result = await client.get(f"{ATTEMPTS}/{attempt['id']}/result", headers=player)
    assert result.json()["data"]["time_taken_seconds"] == 300


async def test_starting_after_time_ran_out_submits_the_old_attempt(client: AsyncClient) -> None:
    time_limit = {"enabled": True, "total_minutes": 5}
    quiz, _ = await published(client, [mcq()], time_limit=time_limit)
    player = await signed_in(client, "player")
    old = await started(client, quiz["id"], player)

    await move_back_in_time(old["id"], minutes=10, limit_minutes=5)
    new = await started(client, quiz["id"], player)
    assert new["id"] != old["id"]
    assert new["status"] == "in_progress"
    saved = await get_db()[COL.attempts].find_one({"_id": ObjectId(old["id"])})
    assert saved is not None
    assert saved["status"] == "submitted"


async def test_player_sees_question_images(client: AsyncClient) -> None:
    owner = await signed_in(client, "owner")
    await verify_email(client, "owner")
    user = await get_db()[COL.users].find_one({"username": "owner"})
    assert user is not None
    image = storage.public_url(f"media/{user['_id']}/cat.png")
    quiz = await create_quiz(client, owner, questions=[{**mcq(), "image_url": image}])
    url = f"{QUIZZES}/{quiz['id']}"
    await client.patch(f"{url}/settings", json={"visibility": "public"}, headers=owner)
    await client.post(f"{url}/publish", headers=owner)

    attempt = await started(client, quiz["id"], guest_name="Asha")
    assert attempt["questions"][0]["image_url"] == image


async def test_deleting_a_quiz_deletes_its_attempts(client: AsyncClient) -> None:
    quiz, owner = await published(client, [mcq()])
    await started(client, quiz["id"], guest_name="Asha")

    await client.delete(f"{QUIZZES}/{quiz['id']}", headers=owner)
    assert await get_db()[COL.attempts].count_documents({}) == 0
