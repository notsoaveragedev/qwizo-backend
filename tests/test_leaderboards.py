from datetime import UTC, datetime, timedelta

from bson import ObjectId
from httpx import AsyncClient

from app.core.collections import COL
from app.core.db import get_db
from app.services.leaderboards import my_rank, top_players
from tests.helpers import signed_in
from tests.test_attempts import answer, published, started, submit
from tests.test_quizzes import mcq


async def play(client: AsyncClient, quiz: dict, player: dict[str, str], choice: str) -> None:
    attempt = await started(client, quiz["id"], player)
    await answer(client, attempt["id"], {quiz["questions"][0]["id"]: [choice]}, player)
    await submit(client, attempt["id"], player)


def board_url(quiz: dict) -> str:
    return f"/api/v1/play/quizzes/{quiz['id']}/leaderboard"


async def user_id(username: str) -> ObjectId:
    user = await get_db()[COL.users].find_one({"username": username})
    assert user is not None
    return user["_id"]


async def test_leaderboard_ranks_best_attempt_per_player_and_respects_privacy(
    client: AsyncClient,
) -> None:
    quiz, _ = await published(client, [mcq()])
    alice, bob = await signed_in(client, "alice"), await signed_in(client, "bob")
    await play(client, quiz, alice, "b")
    await play(client, quiz, bob, "a")
    await play(client, quiz, bob, "b")
    shy = await signed_in(client, "shy")
    hide = {"privacy": {"show_on_leaderboard": False}}
    await client.patch("/api/v1/users/me/settings", json=hide, headers=shy)
    await play(client, quiz, shy, "b")

    board = (await client.get(board_url(quiz))).json()["data"]

    assert board["players"] == 3
    assert {e["player_name"] for e in board["entries"]} == {"alice", "bob", "Anonymous player"}
    assert [e["rank"] for e in board["entries"]] == [1, 2, 3]
    assert all(e["percentage"] == 100.0 for e in board["entries"])
    assert board["you"] is None


async def test_guests_are_left_out(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()])
    guest = await started(client, quiz["id"], guest_name="Guest")
    headers = {"X-Attempt-Token": guest["attempt_token"]}
    await submit(client, guest["id"], headers)

    board = (await client.get(board_url(quiz))).json()["data"]

    assert board["players"] == 0 and board["entries"] == []


async def test_viewer_sees_their_own_rank_outside_the_list(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()])
    await play(client, quiz, await signed_in(client, "alice"), "b")
    me = await signed_in(client, "viewer")
    await play(client, quiz, me, "a")

    res = await client.get(board_url(quiz), params={"limit": 1}, headers=me)

    board = res.json()["data"]
    assert len(board["entries"]) == 1
    assert board["you"]["rank"] == 2 and board["you"]["is_you"] is True


async def test_exact_ties_are_ranked_by_who_finished_first(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()])
    await play(client, quiz, await signed_in(client, "alice"), "b")
    await play(client, quiz, await signed_in(client, "bob"), "b")
    alice, bob = await user_id("alice"), await user_id("bob")
    now = datetime.now(UTC)
    for player, submitted_at in ((alice, now - timedelta(minutes=1)), (bob, now)):
        await get_db()[COL.attempts].update_one(
            {"user_id": player}, {"$set": {"time_taken_ms": 5000, "submitted_at": submitted_at}}
        )

    rows, _ = await top_players(ObjectId(quiz["id"]), 10)
    bobs_rank = await my_rank(ObjectId(quiz["id"]), bob)

    assert [row["_id"] for row in rows] == [alice, bob]
    assert bobs_rank is not None and bobs_rank.rank == 2


async def test_private_quiz_leaderboard_is_hidden(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()], visibility="private")

    res = await client.get(board_url(quiz))

    assert res.status_code == 404


async def test_dashboard_and_analytics(client: AsyncClient) -> None:
    quiz, owner = await published(client, [mcq()])
    await play(client, quiz, await signed_in(client, "alice"), "b")
    await play(client, quiz, await signed_in(client, "bob"), "a")

    stats = (await client.get("/api/v1/dashboard/stats", headers=owner)).json()["data"]
    recent = (await client.get("/api/v1/dashboard/recent", headers=owner)).json()["data"]
    report = (await client.get("/api/v1/analytics", headers=owner)).json()["data"]

    assert stats["quizzes"] == 1 and stats["published"] == 1
    assert stats["attempts"] == 2 and stats["avg_score"] == 50.0
    assert stats["attempts_this_week"] == 2 and stats["attempts_last_week"] == 0
    assert {r["player_name"] for r in recent} == {"alice", "bob"}
    assert report["started"] == 2 and report["completion_rate"] == 100.0
    buckets = {b["range"]: b["count"] for b in report["score_distribution"]}
    assert buckets["0-19"] == 1 and buckets["80-100"] == 1
    assert sum(d["count"] for d in report["attempts_per_day"]) == 2
    assert report["top_quizzes"][0]["attempts"] == 2


async def test_analytics_for_someone_elses_quiz_is_404(client: AsyncClient) -> None:
    quiz, _ = await published(client, [mcq()])
    stranger = await signed_in(client, "stranger")

    res = await client.get("/api/v1/analytics", params={"quiz_id": quiz["id"]}, headers=stranger)

    assert res.status_code == 404


async def test_unknown_timezone_is_400(client: AsyncClient) -> None:
    _, owner = await published(client, [mcq()])

    bad = await client.get("/api/v1/analytics", params={"tz": "Mars/Base"}, headers=owner)
    ok = await client.get("/api/v1/analytics", params={"tz": "Asia/Kolkata"}, headers=owner)

    assert bad.status_code == 400
    assert ok.status_code == 200
