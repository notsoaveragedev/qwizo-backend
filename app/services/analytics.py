from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bson import ObjectId

from app.core.collections import COL
from app.core.db import get_db
from app.schemas.leaderboards import (
    Analytics,
    DashboardStats,
    DayCount,
    RecentAttempt,
    ScoreBucket,
    TopQuiz,
)
from app.services.quizzes import get_owned_quiz, my_quiz_stats
from app.utils.exceptions import BadRequestError

BUCKET_EDGES = [0, 20, 40, 60, 80, 101]
RECENT_LIMIT = 10
TOP_QUIZZES = 5


async def my_quiz_ids(owner: dict[str, Any], quiz_id: ObjectId | None = None) -> list[ObjectId]:
    if quiz_id is not None:
        await get_owned_quiz(owner["_id"], quiz_id)
        return [quiz_id]
    return await get_db()[COL.quizzes].distinct("_id", {"owner_id": owner["_id"]})


def first_count(rows: list[dict[str, Any]]) -> int:
    return rows[0]["n"] if rows else 0


async def attempt_totals(submitted: dict[str, Any]) -> tuple[int, float]:
    pipeline = [
        {"$match": submitted},
        {"$group": {"_id": None, "n": {"$sum": 1}, "avg": {"$avg": "$percentage"}}},
    ]
    rows = await (await get_db()[COL.attempts].aggregate(pipeline)).to_list()
    if not rows:
        return 0, 0
    return rows[0]["n"], round(rows[0]["avg"], 1)


async def count_submitted_between(submitted: dict[str, Any], start: datetime, end: datetime) -> int:
    return await get_db()[COL.attempts].count_documents(
        {**submitted, "submitted_at": {"$gte": start, "$lt": end}}
    )


async def dashboard_stats(owner: dict[str, Any]) -> DashboardStats:
    submitted = {"quiz_id": {"$in": await my_quiz_ids(owner)}, "status": "submitted"}
    counts = await my_quiz_stats(owner)
    attempts, avg_score = await attempt_totals(submitted)
    now = datetime.now(UTC)
    week_ago, two_weeks_ago = now - timedelta(days=7), now - timedelta(days=14)
    return DashboardStats(
        quizzes=counts.total,
        published=counts.published,
        attempts=attempts,
        avg_score=avg_score,
        attempts_this_week=await count_submitted_between(submitted, week_ago, now),
        attempts_last_week=await count_submitted_between(submitted, two_weeks_ago, week_ago),
    )


async def recent_attempts(owner: dict[str, Any]) -> list[RecentAttempt]:
    quizzes = await get_db()[COL.quizzes].find({"owner_id": owner["_id"]}, {"title": 1}).to_list()
    titles = {quiz["_id"]: quiz["title"] for quiz in quizzes}
    attempts = await (
        get_db()[COL.attempts]
        .find(
            {"quiz_id": {"$in": list(titles)}, "status": "submitted"},
            {"quiz_id": 1, "player_name": 1, "percentage": 1, "submitted_at": 1},
        )
        .sort("submitted_at", -1)
        .limit(RECENT_LIMIT)
        .to_list()
    )
    return [
        RecentAttempt(
            quiz_id=str(attempt["quiz_id"]),
            quiz_title=titles[attempt["quiz_id"]],
            player_name=attempt["player_name"],
            percentage=attempt["percentage"],
            submitted_at=attempt["submitted_at"],
        )
        for attempt in attempts
    ]


def check_timezone(timezone: str) -> None:
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise BadRequestError("Unknown timezone", {"field": "tz"}) from None


def score_buckets_stage() -> dict[str, Any]:
    return {
        "$bucket": {
            "groupBy": "$percentage",
            "boundaries": BUCKET_EDGES,
            "default": "other",
            "output": {"count": {"$sum": 1}},
        }
    }


def per_day_stage(timezone: str) -> dict[str, Any]:
    day = {"$dateToString": {"format": "%Y-%m-%d", "date": "$submitted_at", "timezone": timezone}}
    return {"$group": {"_id": day, "count": {"$sum": 1}}}


async def attempt_facets(in_range: dict[str, Any], timezone: str) -> dict[str, Any]:
    finished = {"$match": {"status": "submitted"}}
    pipeline = [
        {"$match": in_range},
        {
            "$facet": {
                "started": [{"$count": "n"}],
                "completed": [finished, {"$count": "n"}],
                "scores": [finished, score_buckets_stage()],
                "per_day": [finished, per_day_stage(timezone), {"$sort": {"_id": 1}}],
            }
        },
    ]
    return (await (await get_db()[COL.attempts].aggregate(pipeline)).to_list())[0]


def to_score_distribution(rows: list[dict[str, Any]]) -> list[ScoreBucket]:
    counts = {row["_id"]: row["count"] for row in rows}
    return [
        ScoreBucket(range=f"{low}-{min(high - 1, 100)}", count=counts.get(low, 0))
        for low, high in pairwise(BUCKET_EDGES)
    ]


def to_day_counts(rows: list[dict[str, Any]]) -> list[DayCount]:
    return [DayCount(date=row["_id"], count=row["count"]) for row in rows]


async def top_quizzes(quiz_ids: list[ObjectId]) -> list[TopQuiz]:
    quizzes = await (
        get_db()[COL.quizzes]
        .find({"_id": {"$in": quiz_ids}}, {"title": 1, "stats": 1})
        .sort("stats.attempts", -1)
        .limit(TOP_QUIZZES)
        .to_list()
    )
    return [
        TopQuiz(
            id=str(quiz["_id"]),
            title=quiz["title"],
            attempts=quiz["stats"]["attempts"],
            avg_score=quiz["stats"]["avg_score"],
        )
        for quiz in quizzes
    ]


async def quiz_analytics(
    owner: dict[str, Any], quiz_id: ObjectId | None, days: int, timezone: str
) -> Analytics:
    check_timezone(timezone)
    quiz_ids = await my_quiz_ids(owner, quiz_id)
    since = datetime.now(UTC) - timedelta(days=days)
    in_range = {"quiz_id": {"$in": quiz_ids}, "started_at": {"$gte": since}}
    facets = await attempt_facets(in_range, timezone)
    started, completed = first_count(facets["started"]), first_count(facets["completed"])
    return Analytics(
        started=started,
        completed=completed,
        completion_rate=round(completed / started * 100, 1) if started else 0,
        score_distribution=to_score_distribution(facets["scores"]),
        attempts_per_day=to_day_counts(facets["per_day"]),
        top_quizzes=await top_quizzes(quiz_ids),
    )
