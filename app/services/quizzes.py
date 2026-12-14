import re
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId

from app.core.collections import COL
from app.core.db import get_db
from app.integrations import storage
from app.schemas.quizzes import (
    MyQuizStats,
    QuizInput,
    QuizResponse,
    QuizStats,
    QuizSummary,
    new_id,
)
from app.utils.exceptions import BadRequestError, NotFoundError
from app.utils.pagination import Page, PageParams


def to_quiz_response(quiz: dict[str, Any]) -> QuizResponse:
    return QuizResponse(
        id=str(quiz["_id"]),
        title=quiz["title"],
        description=quiz["description"],
        status=quiz["status"],
        visibility=quiz["visibility"],
        category=quiz["category"],
        tags=quiz["tags"],
        difficulty=quiz["difficulty"],
        questions=quiz["questions"],
        stats=QuizStats(**quiz["stats"]),
        created_at=quiz["created_at"],
        updated_at=quiz["updated_at"],
    )


def to_quiz_summary(quiz: dict[str, Any]) -> QuizSummary:
    return QuizSummary(
        id=str(quiz["_id"]),
        title=quiz["title"],
        status=quiz["status"],
        category=quiz["category"],
        difficulty=quiz["difficulty"],
        question_count=len(quiz["questions"]),
        stats=QuizStats(**quiz["stats"]),
        updated_at=quiz["updated_at"],
    )


def check_images(owner_id: ObjectId, data: QuizInput) -> None:
    own_folder = storage.public_url(f"{storage.MEDIA}/{owner_id}/")
    for question in data.questions:
        if question.image_url and not question.image_url.startswith(own_folder):
            raise BadRequestError("Upload question images with /media/upload-url first")


async def get_owned_quiz(owner_id: ObjectId, quiz_id: ObjectId) -> dict[str, Any]:
    quiz = await get_db()[COL.quizzes].find_one({"_id": quiz_id, "owner_id": owner_id})
    if quiz is None:
        raise NotFoundError("Quiz not found")
    return quiz


async def create_quiz(owner: dict[str, Any], data: QuizInput) -> QuizResponse:
    check_images(owner["_id"], data)
    now = datetime.now(UTC)
    quiz = {
        "owner_id": owner["_id"],
        **data.model_dump(),
        "status": "draft",
        "visibility": "private",
        "category": "",
        "tags": [],
        "difficulty": "medium",
        "stats": QuizStats().model_dump(),
        "created_at": now,
        "updated_at": now,
    }
    result = await get_db()[COL.quizzes].insert_one(quiz)
    quiz["_id"] = result.inserted_id
    return to_quiz_response(quiz)


async def replace_quiz(owner: dict[str, Any], quiz_id: ObjectId, data: QuizInput) -> QuizResponse:
    await get_owned_quiz(owner["_id"], quiz_id)
    check_images(owner["_id"], data)
    content = {**data.model_dump(), "updated_at": datetime.now(UTC)}
    await get_db()[COL.quizzes].update_one({"_id": quiz_id}, {"$set": content})
    return to_quiz_response(await get_owned_quiz(owner["_id"], quiz_id))


async def list_my_quizzes(
    owner: dict[str, Any], params: PageParams, status: str | None, search: str | None
) -> Page[QuizSummary]:
    query: dict[str, Any] = {"owner_id": owner["_id"]}
    if status:
        query["status"] = status
    if search:
        query["title"] = {"$regex": re.escape(search), "$options": "i"}

    quizzes = get_db()[COL.quizzes]
    cursor = (
        quizzes.find(query)
        .sort([("updated_at", -1), ("_id", -1)])
        .skip(params.skip)
        .limit(params.page_size)
    )
    return Page(
        items=[to_quiz_summary(quiz) for quiz in await cursor.to_list()],
        page=params.page,
        page_size=params.page_size,
        total=await quizzes.count_documents(query),
    )


async def delete_quiz(owner: dict[str, Any], quiz_id: ObjectId) -> None:
    result = await get_db()[COL.quizzes].delete_one({"_id": quiz_id, "owner_id": owner["_id"]})
    if result.deleted_count == 0:
        raise NotFoundError("Quiz not found")


async def duplicate_quiz(owner: dict[str, Any], quiz_id: ObjectId) -> QuizResponse:
    original = await get_owned_quiz(owner["_id"], quiz_id)
    copy = QuizInput(
        title=f"{original['title']} (copy)"[:120],
        description=original["description"],
        questions=[{**question, "id": new_id()} for question in original["questions"]],
    )
    return await create_quiz(owner, copy)


async def my_quiz_stats(owner: dict[str, Any]) -> MyQuizStats:
    pipeline = [
        {"$match": {"owner_id": owner["_id"]}},
        {
            "$group": {
                "_id": None,
                "total": {"$sum": 1},
                "published": {"$sum": {"$cond": [{"$eq": ["$status", "published"]}, 1, 0]}},
                "drafts": {"$sum": {"$cond": [{"$eq": ["$status", "draft"]}, 1, 0]}},
                "total_attempts": {"$sum": "$stats.attempts"},
                "total_views": {"$sum": "$stats.views"},
                "total_saves": {"$sum": "$stats.saves"},
            }
        },
    ]
    rows = await (await get_db()[COL.quizzes].aggregate(pipeline)).to_list()
    if not rows:
        return MyQuizStats()
    rows[0].pop("_id")
    return MyQuizStats(**rows[0])
