from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.core.collections import COL
from app.core.db import get_db
from app.core.deps import Auth
from app.schemas.arena import ArenaAuthor, ArenaPage, ArenaQuiz, ArenaStats
from app.schemas.quizzes import Schedule
from app.services.quizzes import get_owned_quiz
from app.utils.cursor import decode_cursor, encode_cursor
from app.utils.exceptions import BadRequestError, ForbiddenError, NotFoundError

IN_ARENA = {"arena_listed": True, "status": "published", "visibility": "public"}
CARD_FIELDS = {
    "owner_id": 1,
    "title": 1,
    "description": 1,
    "category": 1,
    "tags": 1,
    "difficulty": 1,
    "schedule": 1,
    "stats": 1,
    "enrolled_count": 1,
    "rating": 1,
    "created_at": 1,
    "question_count": {"$size": "$questions"},
}
SORT_FIELDS = {"newest": "created_at", "popular": "stats.attempts"}
MAX_SAVED = 100


@dataclass
class ViewerLinks:
    enrolled: set[ObjectId] = field(default_factory=set)
    saved: set[ObjectId] = field(default_factory=set)
    attempted: set[ObjectId] = field(default_factory=set)


def schedule_of(quiz: dict[str, Any]) -> Schedule:
    return Schedule(**quiz.get("schedule", {}))


def arena_status(schedule: Schedule, now: datetime) -> str:
    starts_at, ends_at = schedule.starts_at, schedule.ends_at
    if starts_at is None and ends_at is None:
        return "open"
    if ends_at and now >= ends_at:
        return "ended"
    if starts_at and now < starts_at:
        return "upcoming"
    return "live"


def status_condition(status: str, now: datetime) -> dict[str, Any]:
    no_schedule = {"schedule.starts_at": None, "schedule.ends_at": None}
    if status == "open":
        return no_schedule
    if status == "ended":
        return {"schedule.ends_at": {"$lte": now}}
    if status == "upcoming":
        return {"schedule.starts_at": {"$gt": now}}
    return {
        "$nor": [no_schedule],
        "$and": [
            {"$or": [{"schedule.starts_at": None}, {"schedule.starts_at": {"$lte": now}}]},
            {"$or": [{"schedule.ends_at": None}, {"schedule.ends_at": {"$gt": now}}]},
        ],
    }


def sort_value(quiz: dict[str, Any], sort: str) -> Any:
    return quiz["created_at"] if sort == "newest" else quiz["stats"]["attempts"]


def cursor_value(sort: str, value: Any) -> Any:
    if sort == "popular" and type(value) is int:
        return value
    if sort == "newest" and isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError as exc:
            raise BadRequestError("Invalid cursor") from exc
    raise BadRequestError("Invalid cursor")


def after_cursor(sort: str, cursor: str) -> dict[str, Any]:
    raw_value, last_id = decode_cursor(cursor)
    value = cursor_value(sort, raw_value)
    sort_field = SORT_FIELDS[sort]
    return {"$or": [{sort_field: {"$lt": value}}, {sort_field: value, "_id": {"$lt": last_id}}]}


def arena_conditions(
    search: str | None, category: str | None, status: str | None, now: datetime
) -> list[dict[str, Any]]:
    conditions: list[dict[str, Any]] = [IN_ARENA]
    if category:
        conditions.append({"category": category})
    if search:
        conditions.append({"$text": {"$search": search}})
    if status:
        conditions.append(status_condition(status, now))
    return conditions


async def list_arena(
    viewer: Auth | None,
    search: str | None,
    category: str | None,
    status: str | None,
    sort: str,
    cursor: str | None,
    limit: int,
) -> ArenaPage:
    now = datetime.now(UTC)
    conditions = arena_conditions(search, category, status, now)
    if cursor:
        conditions.append(after_cursor(sort, cursor))

    found = await (
        get_db()[COL.quizzes]
        .find({"$and": conditions}, CARD_FIELDS)
        .sort([(SORT_FIELDS[sort], -1), ("_id", -1)])
        .limit(limit + 1)
        .to_list()
    )
    quizzes = found[:limit]
    next_cursor = None
    if len(found) > limit:
        last = quizzes[-1]
        next_cursor = encode_cursor(sort_value(last, sort), last["_id"])

    viewer_id = viewer.user["_id"] if viewer else None
    return ArenaPage(items=await to_arena_quizzes(quizzes, viewer_id, now), next_cursor=next_cursor)


async def find_authors(quizzes: list[dict[str, Any]]) -> dict[ObjectId, dict[str, Any]]:
    owner_ids = [quiz["owner_id"] for quiz in quizzes]
    users = get_db()[COL.users].find(
        {"_id": {"$in": owner_ids}}, {"display_name": 1, "username": 1}
    )
    return {user["_id"]: user for user in await users.to_list()}


async def find_viewer_links(viewer_id: ObjectId | None, quiz_ids: list[ObjectId]) -> ViewerLinks:
    if viewer_id is None:
        return ViewerLinks()
    db = get_db()
    viewer_filter = {"user_id": viewer_id, "quiz_id": {"$in": quiz_ids}}
    finished = {**viewer_filter, "status": "submitted"}
    return ViewerLinks(
        enrolled=set(await db[COL.enrollments].distinct("quiz_id", viewer_filter)),
        saved=set(await db[COL.saved_quizzes].distinct("quiz_id", viewer_filter)),
        attempted=set(await db[COL.attempts].distinct("quiz_id", finished)),
    )


def average_rating(quiz: dict[str, Any]) -> float | None:
    rating = quiz.get("rating", {"sum": 0, "count": 0})
    return round(rating["sum"] / rating["count"], 1) if rating["count"] else None


def to_arena_quiz(
    quiz: dict[str, Any], author: dict[str, Any], links: ViewerLinks, now: datetime
) -> ArenaQuiz:
    schedule = schedule_of(quiz)
    return ArenaQuiz(
        id=str(quiz["_id"]),
        title=quiz["title"],
        description=quiz["description"],
        category=quiz["category"],
        tags=quiz["tags"],
        difficulty=quiz["difficulty"],
        question_count=quiz["question_count"],
        attempts=quiz["stats"]["attempts"],
        enrolled=quiz.get("enrolled_count", 0),
        rating=average_rating(quiz),
        author=ArenaAuthor(
            name=author.get("display_name", "Unknown"), username=author.get("username", "")
        ),
        status=arena_status(schedule, now),
        starts_at=schedule.starts_at,
        ends_at=schedule.ends_at,
        is_enrolled=quiz["_id"] in links.enrolled,
        is_saved=quiz["_id"] in links.saved,
        has_attempted=quiz["_id"] in links.attempted,
    )


async def to_arena_quizzes(
    quizzes: list[dict[str, Any]], viewer_id: ObjectId | None, now: datetime
) -> list[ArenaQuiz]:
    authors = await find_authors(quizzes)
    links = await find_viewer_links(viewer_id, [quiz["_id"] for quiz in quizzes])
    return [to_arena_quiz(quiz, authors.get(quiz["owner_id"], {}), links, now) for quiz in quizzes]


async def arena_stats() -> ArenaStats:
    quizzes = get_db()[COL.quizzes]
    now = datetime.now(UTC)
    return ArenaStats(
        live=await quizzes.count_documents({**IN_ARENA, **status_condition("live", now)}),
        upcoming=await quizzes.count_documents({**IN_ARENA, **status_condition("upcoming", now)}),
        listed=await quizzes.count_documents(IN_ARENA),
    )


def listing_problems(quiz: dict[str, Any]) -> list[str]:
    problems = []
    if quiz["status"] != "published":
        problems.append("Publish the quiz first")
    if quiz["visibility"] != "public":
        problems.append("Make the quiz public")
    if not quiz["category"]:
        problems.append("Choose a category")
    return problems


async def set_listed(owner: dict[str, Any], quiz_id: ObjectId, listed: bool) -> None:
    quiz = await get_owned_quiz(owner["_id"], quiz_id)
    problems = listing_problems(quiz) if listed else []
    if problems:
        raise BadRequestError("This quiz can't be listed yet", {"problems": problems})
    await get_db()[COL.quizzes].update_one({"_id": quiz_id}, {"$set": {"arena_listed": listed}})


async def get_arena_quiz(quiz_id: ObjectId) -> dict[str, Any]:
    quiz = await get_db()[COL.quizzes].find_one({"_id": quiz_id, **IN_ARENA})
    if quiz is None:
        raise NotFoundError("Quiz not found")
    return quiz


async def add_user_quiz_row(collection: str, user_id: ObjectId, quiz_id: ObjectId) -> bool:
    try:
        await get_db()[collection].insert_one(
            {"user_id": user_id, "quiz_id": quiz_id, "created_at": datetime.now(UTC)}
        )
    except DuplicateKeyError:
        return False
    return True


async def remove_user_quiz_row(collection: str, user_id: ObjectId, quiz_id: ObjectId) -> bool:
    result = await get_db()[collection].delete_one({"user_id": user_id, "quiz_id": quiz_id})
    return result.deleted_count == 1


async def change_counter(quiz_id: ObjectId, counter: str, amount: int) -> None:
    await get_db()[COL.quizzes].update_one({"_id": quiz_id}, {"$inc": {counter: amount}})


async def enroll(user: dict[str, Any], quiz_id: ObjectId) -> None:
    quiz = await get_arena_quiz(quiz_id)
    if arena_status(schedule_of(quiz), datetime.now(UTC)) != "upcoming":
        raise BadRequestError("You can only enroll in upcoming quizzes")
    if await add_user_quiz_row(COL.enrollments, user["_id"], quiz_id):
        await change_counter(quiz_id, "enrolled_count", 1)


async def unenroll(user: dict[str, Any], quiz_id: ObjectId) -> None:
    if await remove_user_quiz_row(COL.enrollments, user["_id"], quiz_id):
        await change_counter(quiz_id, "enrolled_count", -1)


async def save(user: dict[str, Any], quiz_id: ObjectId) -> None:
    await get_arena_quiz(quiz_id)
    if await add_user_quiz_row(COL.saved_quizzes, user["_id"], quiz_id):
        await change_counter(quiz_id, "stats.saves", 1)


async def unsave(user: dict[str, Any], quiz_id: ObjectId) -> None:
    if await remove_user_quiz_row(COL.saved_quizzes, user["_id"], quiz_id):
        await change_counter(quiz_id, "stats.saves", -1)


async def save_rating(user_id: ObjectId, quiz_id: ObjectId, value: int) -> dict[str, Any] | None:
    return await get_db()[COL.ratings].find_one_and_update(
        {"user_id": user_id, "quiz_id": quiz_id},
        {"$set": {"value": value, "updated_at": datetime.now(UTC)}},
        upsert=True,
    )


async def check_can_rate(user: dict[str, Any], quiz_id: ObjectId) -> None:
    quizzes = get_db()[COL.quizzes]
    if await quizzes.count_documents({"_id": quiz_id, "status": "published"}) == 0:
        raise NotFoundError("Quiz not found")
    played = await get_db()[COL.attempts].find_one(
        {"quiz_id": quiz_id, "user_id": user["_id"], "status": "submitted"}
    )
    if played is None:
        raise ForbiddenError("Finish the quiz before rating it")


async def rate(user: dict[str, Any], quiz_id: ObjectId, value: int) -> None:
    await check_can_rate(user, quiz_id)
    try:
        previous = await save_rating(user["_id"], quiz_id, value)
    except DuplicateKeyError:
        previous = await save_rating(user["_id"], quiz_id, value)
    old_value = previous["value"] if previous else 0
    await get_db()[COL.quizzes].update_one(
        {"_id": quiz_id},
        {"$inc": {"rating.sum": value - old_value, "rating.count": 0 if previous else 1}},
    )


async def list_saved(user: dict[str, Any]) -> list[ArenaQuiz]:
    links = (
        await get_db()[COL.saved_quizzes]
        .find({"user_id": user["_id"]})
        .sort("created_at", -1)
        .limit(MAX_SAVED)
        .to_list()
    )
    saved_ids = [link["quiz_id"] for link in links]
    found = await (
        get_db()[COL.quizzes].find({"_id": {"$in": saved_ids}, **IN_ARENA}, CARD_FIELDS).to_list()
    )
    by_id = {quiz["_id"]: quiz for quiz in found}
    quizzes = [by_id[quiz_id] for quiz_id in saved_ids if quiz_id in by_id]
    return await to_arena_quizzes(quizzes, user["_id"], datetime.now(UTC))
