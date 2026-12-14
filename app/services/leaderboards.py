from typing import Any

from bson import ObjectId

from app.core.collections import COL
from app.core.db import get_db
from app.core.deps import Auth
from app.schemas.leaderboards import LeaderboardEntry, LeaderboardResponse
from app.schemas.users import Privacy
from app.services.play import find_valid_share_link, get_playable_quiz

ANONYMOUS = "Anonymous player"
BEST_FIRST = {"percentage": -1, "time_taken_ms": 1, "submitted_at": 1}


def finished_by_players(quiz_id: ObjectId) -> dict[str, Any]:
    return {"quiz_id": quiz_id, "status": "submitted", "user_id": {"$type": "objectId"}}


def best_attempts_pipeline(quiz_id: ObjectId) -> list[dict[str, Any]]:
    return [
        {"$match": finished_by_players(quiz_id)},
        {"$sort": BEST_FIRST},
        {
            "$group": {
                "_id": "$user_id",
                "percentage": {"$first": "$percentage"},
                "time_taken_ms": {"$first": "$time_taken_ms"},
                "submitted_at": {"$first": "$submitted_at"},
            }
        },
        {"$sort": {**BEST_FIRST, "_id": 1}},
    ]


async def top_players(quiz_id: ObjectId, limit: int) -> tuple[list[dict[str, Any]], int]:
    pipeline = [
        *best_attempts_pipeline(quiz_id),
        {"$facet": {"top": [{"$limit": limit}], "count": [{"$count": "players"}]}},
    ]
    result = (await (await get_db()[COL.attempts].aggregate(pipeline)).to_list())[0]
    players = result["count"][0]["players"] if result["count"] else 0
    return result["top"], players


def shown_name(user: dict[str, Any]) -> str:
    if Privacy(**user.get("privacy", {})).show_on_leaderboard:
        return user["display_name"]
    return ANONYMOUS


async def public_names(user_ids: list[ObjectId]) -> dict[ObjectId, str]:
    users = (
        await get_db()[COL.users]
        .find(
            {"_id": {"$in": user_ids}, "deleted_at": None},
            {"display_name": 1, "privacy": 1},
        )
        .to_list()
    )
    return {user["_id"]: shown_name(user) for user in users}


def beats(best: dict[str, Any]) -> dict[str, Any]:
    return {
        "$or": [
            {"percentage": {"$gt": best["percentage"]}},
            {"percentage": best["percentage"], "time_taken_ms": {"$lt": best["time_taken_ms"]}},
            {
                "percentage": best["percentage"],
                "time_taken_ms": best["time_taken_ms"],
                "submitted_at": {"$lt": best["submitted_at"]},
            },
        ]
    }


def to_entry(rank: int, row: dict[str, Any], name: str, is_you: bool) -> LeaderboardEntry:
    return LeaderboardEntry(
        rank=rank,
        player_name=name,
        percentage=row["percentage"],
        time_taken_seconds=row["time_taken_ms"] // 1000,
        is_you=is_you,
    )


async def my_rank(quiz_id: ObjectId, user_id: ObjectId) -> LeaderboardEntry | None:
    attempts = get_db()[COL.attempts]
    my_best = await attempts.find_one(
        {**finished_by_players(quiz_id), "user_id": user_id}, sort=list(BEST_FIRST.items())
    )
    if my_best is None:
        return None
    pipeline = [*best_attempts_pipeline(quiz_id), {"$match": beats(my_best)}, {"$count": "n"}]
    better = await (await attempts.aggregate(pipeline)).to_list()
    rank = 1 + (better[0]["n"] if better else 0)
    return to_entry(rank, my_best, "You", is_you=True)


async def get_leaderboard(
    quiz_id: ObjectId, share_token: str | None, viewer: Auth | None, limit: int
) -> LeaderboardResponse:
    await get_playable_quiz(quiz_id, await find_valid_share_link(share_token))
    rows, players = await top_players(quiz_id, limit)
    names = await public_names([row["_id"] for row in rows])
    viewer_id = viewer.user["_id"] if viewer else None
    entries = [
        to_entry(rank, row, names.get(row["_id"], ANONYMOUS), is_you=row["_id"] == viewer_id)
        for rank, row in enumerate(rows, start=1)
    ]
    you = await my_rank(quiz_id, viewer_id) if viewer_id else None
    return LeaderboardResponse(entries=entries, players=players, you=you)
