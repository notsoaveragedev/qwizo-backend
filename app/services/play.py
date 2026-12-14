from datetime import UTC, datetime
from typing import Any

from bson import ObjectId

from app.core.collections import COL
from app.core.db import get_db
from app.schemas.quizzes import PlayerQuizResponse, QuizSettings, Schedule
from app.utils.exceptions import NotFoundError


async def find_valid_share_link(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    now = datetime.now(UTC)
    return await get_db()[COL.share_links].find_one(
        {"token": token, "$or": [{"expires_at": None}, {"expires_at": {"$gt": now}}]}
    )


async def get_playable_quiz(quiz_id: ObjectId, link: dict[str, Any] | None) -> dict[str, Any]:
    quiz = await get_db()[COL.quizzes].find_one({"_id": quiz_id, "status": "published"})
    if quiz is None or quiz["visibility"] == "private":
        raise NotFoundError("Quiz not found")
    if quiz["visibility"] == "public":
        return quiz
    if link is None or link["quiz_id"] != quiz_id:
        raise NotFoundError("Quiz not found")
    return quiz


async def get_quiz_by_share_token(token: str) -> dict[str, Any]:
    link = await find_valid_share_link(token)
    if link is None:
        raise NotFoundError("This link is invalid or has expired")
    return await get_playable_quiz(link["quiz_id"], link)


def to_player_quiz(quiz: dict[str, Any], author_name: str) -> PlayerQuizResponse:
    settings = QuizSettings(**quiz.get("settings", {}))
    time_limit = settings.time_limit
    return PlayerQuizResponse(
        id=str(quiz["_id"]),
        title=quiz["title"],
        description=quiz["description"],
        category=quiz["category"],
        difficulty=quiz["difficulty"],
        question_count=len(quiz["questions"]),
        passing_score=settings.passing_score,
        time_limit_minutes=time_limit.total_minutes if time_limit.enabled else None,
        max_attempts=settings.max_attempts,
        author_name=author_name,
        schedule=Schedule(**quiz.get("schedule", {})),
    )


async def open_quiz(quiz: dict[str, Any]) -> PlayerQuizResponse:
    await get_db()[COL.quizzes].update_one({"_id": quiz["_id"]}, {"$inc": {"stats.views": 1}})
    author = await get_db()[COL.users].find_one({"_id": quiz["owner_id"]}, {"display_name": 1})
    return to_player_quiz(quiz, author["display_name"] if author else "Unknown")
