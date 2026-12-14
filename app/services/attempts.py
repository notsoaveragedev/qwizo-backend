import random
from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.core.collections import COL
from app.core.db import get_db
from app.core.deps import Auth
from app.core.security import hash_token, new_random_token, token_matches_hash
from app.realtime.events import leaderboard_changed
from app.schemas.attempts import (
    AttemptResponse,
    AttemptSummary,
    PlayerQuestion,
    QuestionReview,
    ResultResponse,
    StartAttemptRequest,
)
from app.schemas.quizzes import QuizSettings, Schedule
from app.services.play import find_valid_share_link, get_playable_quiz
from app.services.questions import CHOICE_TYPES
from app.services.quizzes import get_owned_quiz
from app.services.rate_limits import check_limit
from app.services.scoring import is_correct, score_attempt
from app.utils.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.utils.pagination import Page, PageParams

DEADLINE_GRACE = timedelta(seconds=5)
STARTS_PER_MINUTE = 10
MAX_SHORT_ANSWER = 200


def settings_of(quiz: dict[str, Any]) -> QuizSettings:
    return QuizSettings(**quiz.get("settings", {}))


def schedule_of(quiz: dict[str, Any]) -> Schedule:
    return Schedule(**quiz.get("schedule", {}))


async def find_attempt(attempt_id: ObjectId) -> dict[str, Any]:
    attempt = await get_db()[COL.attempts].find_one({"_id": attempt_id})
    if attempt is None:
        raise NotFoundError("Attempt not found")
    return attempt


def is_players_attempt(attempt: dict[str, Any], auth: Auth | None, token: str | None) -> bool:
    if attempt["user_id"] is not None:
        return auth is not None and attempt["user_id"] == auth.user["_id"]
    return token is not None and token_matches_hash(token, attempt["attempt_token_hash"])


def is_past_deadline(attempt: dict[str, Any]) -> bool:
    deadline = attempt["deadline_at"]
    return deadline is not None and datetime.now(UTC) > deadline + DEADLINE_GRACE


async def get_own_attempt(
    attempt_id: ObjectId, auth: Auth | None, attempt_token: str | None
) -> dict[str, Any]:
    attempt = await find_attempt(attempt_id)
    if not is_players_attempt(attempt, auth, attempt_token):
        raise NotFoundError("Attempt not found")
    if attempt["status"] == "in_progress" and is_past_deadline(attempt):
        attempt = await submit(attempt)
    return attempt


def to_attempt_response(
    attempt: dict[str, Any], attempt_token: str | None = None
) -> AttemptResponse:
    return AttemptResponse(
        id=str(attempt["_id"]),
        quiz_id=str(attempt["quiz_id"]),
        status=attempt["status"],
        questions=[PlayerQuestion(**question) for question in attempt["questions"]],
        answers=attempt["answers"],
        started_at=attempt["started_at"],
        deadline_at=attempt["deadline_at"],
        attempt_token=attempt_token,
    )


async def get_attempt_response(
    attempt_id: ObjectId, auth: Auth | None, attempt_token: str | None
) -> AttemptResponse:
    return to_attempt_response(await get_own_attempt(attempt_id, auth, attempt_token))


def check_schedule(quiz: dict[str, Any]) -> None:
    now = datetime.now(UTC)
    schedule = schedule_of(quiz)
    if schedule.starts_at and now < schedule.starts_at:
        raise ForbiddenError("This quiz hasn't started yet")
    if schedule.ends_at and now >= schedule.ends_at:
        raise ForbiddenError("This quiz has ended")


async def check_attempt_limits(quiz: dict[str, Any], user_id: ObjectId) -> None:
    settings = settings_of(quiz)
    used = await get_db()[COL.attempts].count_documents(
        {"quiz_id": quiz["_id"], "user_id": user_id}
    )
    if used and not settings.allow_retake:
        raise ForbiddenError("This quiz can only be taken once")
    if used >= settings.max_attempts:
        raise ForbiddenError(f"You've used all {settings.max_attempts} attempts")


def shuffled(items: list[Any], shuffle: bool) -> list[Any]:
    items = list(items)
    if shuffle:
        random.shuffle(items)
    return items


def snapshot_questions(quiz: dict[str, Any]) -> list[dict[str, Any]]:
    settings = settings_of(quiz)
    questions = shuffled(quiz["questions"], settings.shuffle_questions)
    return [
        {**question, "options": shuffled(question["options"], settings.shuffle_options)}
        for question in questions
    ]


def deadline_for(quiz: dict[str, Any], now: datetime) -> datetime | None:
    time_limit = settings_of(quiz).time_limit
    limits = [schedule_of(quiz).ends_at]
    if time_limit.enabled:
        limits.append(now + timedelta(minutes=time_limit.total_minutes))
    limits = [limit for limit in limits if limit is not None]
    return min(limits) if limits else None


async def find_in_progress(quiz_id: ObjectId, user_id: ObjectId) -> dict[str, Any] | None:
    return await get_db()[COL.attempts].find_one(
        {"quiz_id": quiz_id, "user_id": user_id, "status": "in_progress"}
    )


async def resume_attempt(quiz: dict[str, Any], user_id: ObjectId) -> dict[str, Any] | None:
    current = await find_in_progress(quiz["_id"], user_id)
    if current is not None and is_past_deadline(current):
        await submit(current)
        return None
    return current


def build_attempt(
    quiz: dict[str, Any], auth: Auth | None, guest_name: str | None, attempt_token: str | None
) -> dict[str, Any]:
    now = datetime.now(UTC)
    settings = settings_of(quiz)
    return {
        "quiz_id": quiz["_id"],
        "user_id": auth.user["_id"] if auth else None,
        "player_name": auth.user["display_name"] if auth else guest_name,
        "attempt_token_hash": hash_token(attempt_token) if attempt_token else None,
        "questions": snapshot_questions(quiz),
        "passing_score": settings.passing_score,
        "show_answers": settings.show_answers,
        "answers": {},
        "grades": {},
        "status": "in_progress",
        "started_at": now,
        "deadline_at": deadline_for(quiz, now),
        "submitted_at": None,
    }


async def start_attempt(
    quiz_id: ObjectId, data: StartAttemptRequest, auth: Auth | None, ip: str | None
) -> AttemptResponse:
    await check_limit("start_attempt", ip or "unknown", STARTS_PER_MINUTE, timedelta(minutes=1))
    quiz = await get_playable_quiz(quiz_id, await find_valid_share_link(data.share_token))
    check_schedule(quiz)

    if auth is not None:
        current = await resume_attempt(quiz, auth.user["_id"])
        if current is not None:
            return to_attempt_response(current)
        await check_attempt_limits(quiz, auth.user["_id"])
    elif not data.guest_name:
        raise BadRequestError("Enter your name to play as a guest", {"field": "guest_name"})

    attempt_token = new_random_token() if auth is None else None
    attempt = build_attempt(quiz, auth, data.guest_name, attempt_token)
    try:
        result = await get_db()[COL.attempts].insert_one(attempt)
    except DuplicateKeyError as exc:
        current = await find_in_progress(quiz_id, attempt["user_id"])
        if current is None:
            raise ConflictError("Please try again") from exc
        return to_attempt_response(current)
    attempt["_id"] = result.inserted_id
    return to_attempt_response(attempt, attempt_token=attempt_token)


def check_answer_format(question: dict[str, Any], answer: list[str]) -> None:
    details = {"question_id": question["id"]}
    if question["type"] in CHOICE_TYPES:
        option_ids = {option["id"] for option in question["options"]}
        if not set(answer) <= option_ids:
            raise BadRequestError("Unknown option", details)
        if question["type"] != "multiple-select" and len(answer) > 1:
            raise BadRequestError("Pick one option", details)
    elif len(answer) > 1:
        raise BadRequestError("Send one text answer", details)
    elif question["type"] == "short-answer" and answer and len(answer[0]) > MAX_SHORT_ANSWER:
        raise BadRequestError("Short answers are 200 characters max", details)


async def save_answers(attempt: dict[str, Any], answers: dict[str, list[str]]) -> None:
    if attempt["status"] != "in_progress":
        raise BadRequestError("This attempt is already submitted")
    questions = {question["id"]: question for question in attempt["questions"]}
    for question_id, answer in answers.items():
        if question_id not in questions:
            raise BadRequestError("Unknown question", {"question_id": question_id})
        check_answer_format(questions[question_id], answer)

    fields = {f"answers.{question_id}": answer for question_id, answer in answers.items()}
    result = await get_db()[COL.attempts].update_one(
        {"_id": attempt["_id"], "status": "in_progress"}, {"$set": fields}
    )
    if result.matched_count == 0:
        raise BadRequestError("This attempt is already submitted")


async def add_to_quiz_stats(quiz_id: ObjectId, percentage_change: float, new_attempt: bool) -> None:
    await get_db()[COL.quizzes].update_one(
        {"_id": quiz_id},
        [
            {
                "$set": {
                    "stats.attempts": {"$add": ["$stats.attempts", 1 if new_attempt else 0]},
                    "stats.score_sum": {
                        "$add": [{"$ifNull": ["$stats.score_sum", 0]}, percentage_change]
                    },
                }
            },
            {
                "$set": {
                    "stats.avg_score": {
                        "$round": [{"$divide": ["$stats.score_sum", "$stats.attempts"]}, 1]
                    }
                }
            },
        ],
    )


async def submit(attempt: dict[str, Any]) -> dict[str, Any]:
    scores = score_attempt(attempt["questions"], attempt["answers"], attempt["grades"])
    now = datetime.now(UTC)
    finished_at = min(now, attempt["deadline_at"]) if attempt["deadline_at"] else now
    fields = {
        **scores,
        "passed": scores["percentage"] >= attempt["passing_score"],
        "status": "submitted",
        "submitted_at": now,
        "time_taken_ms": int((finished_at - attempt["started_at"]).total_seconds() * 1000),
    }
    submitted = await get_db()[COL.attempts].find_one_and_update(
        {"_id": attempt["_id"], "status": "in_progress"},
        {"$set": fields},
        return_document=ReturnDocument.AFTER,
    )
    if submitted is None:
        return await find_attempt(attempt["_id"])
    await add_to_quiz_stats(attempt["quiz_id"], scores["percentage"], new_attempt=True)
    await leaderboard_changed(attempt["quiz_id"])
    return submitted


async def submit_attempt(
    attempt_id: ObjectId, auth: Auth | None, attempt_token: str | None
) -> ResultResponse:
    attempt = await get_own_attempt(attempt_id, auth, attempt_token)
    if attempt["status"] == "in_progress":
        attempt = await submit(attempt)
    return await get_result(attempt, auth)


async def can_play_again(attempt: dict[str, Any], auth: Auth | None) -> bool:
    if auth is None:
        return True
    quiz = await get_db()[COL.quizzes].find_one({"_id": attempt["quiz_id"]}, {"settings": 1})
    if quiz is None:
        return False
    settings = settings_of(quiz)
    used = await get_db()[COL.attempts].count_documents(
        {"quiz_id": attempt["quiz_id"], "user_id": auth.user["_id"]}
    )
    return settings.allow_retake and used < settings.max_attempts


def review_question(question: dict[str, Any], attempt: dict[str, Any]) -> QuestionReview:
    answer = attempt["answers"].get(question["id"], [])
    is_right = is_correct(question, answer)
    if is_right is None and question["id"] in attempt["grades"]:
        is_right = attempt["grades"][question["id"]] >= question["points"]
    return QuestionReview(
        question_id=question["id"],
        text=question["text"],
        your_answer=answer,
        is_correct=is_right,
        correct_answers=question["correct_answers"] or None,
        explanation=question["explanation"] or None,
    )


def to_result_response(attempt: dict[str, Any], reveal_key: bool) -> ResultResponse:
    review = None
    if attempt["show_answers"] and reveal_key:
        review = [review_question(question, attempt) for question in attempt["questions"]]
    return ResultResponse(
        attempt_id=str(attempt["_id"]),
        score=attempt["score"],
        max_score=attempt["max_score"],
        percentage=attempt["percentage"],
        correct=attempt["correct"],
        wrong=attempt["wrong"],
        pending_review=attempt["pending_review"],
        passed=attempt["passed"],
        time_taken_seconds=attempt["time_taken_ms"] // 1000,
        review=review,
    )


async def get_result(attempt: dict[str, Any], auth: Auth | None) -> ResultResponse:
    if attempt["status"] != "submitted":
        raise BadRequestError("Submit the attempt to see the result")
    reveal_key = not await can_play_again(attempt, auth)
    return to_result_response(attempt, reveal_key)


async def read_result(
    attempt_id: ObjectId, auth: Auth | None, attempt_token: str | None
) -> ResultResponse:
    return await get_result(await get_own_attempt(attempt_id, auth, attempt_token), auth)


def to_attempt_summary(attempt: dict[str, Any]) -> AttemptSummary:
    return AttemptSummary(
        id=str(attempt["_id"]),
        player_name=attempt["player_name"],
        status=attempt["status"],
        percentage=attempt.get("percentage"),
        pending_review=attempt.get("pending_review", 0),
        started_at=attempt["started_at"],
        submitted_at=attempt["submitted_at"],
    )


async def list_quiz_attempts(
    owner: dict[str, Any], quiz_id: ObjectId, params: PageParams, needs_review: bool
) -> Page[AttemptSummary]:
    await get_owned_quiz(owner["_id"], quiz_id)
    query: dict[str, Any] = {"quiz_id": quiz_id}
    if needs_review:
        query["pending_review"] = {"$gt": 0}
    attempts = get_db()[COL.attempts]
    cursor = (
        attempts.find(query, {"questions": 0})
        .sort([("started_at", -1), ("_id", -1)])
        .skip(params.skip)
        .limit(params.page_size)
    )
    return Page(
        items=[to_attempt_summary(attempt) for attempt in await cursor.to_list()],
        page=params.page,
        page_size=params.page_size,
        total=await attempts.count_documents(query),
    )


def check_gradable(attempt: dict[str, Any], question_id: str, points: float) -> None:
    question = next((q for q in attempt["questions"] if q["id"] == question_id), None)
    if question is None:
        raise NotFoundError("Question not found")
    if question["type"] != "descriptive":
        raise BadRequestError("Only descriptive answers are graded by hand")
    if points > question["points"]:
        raise BadRequestError(f"At most {question['points']} points", {"field": "points"})


async def grade_answer(
    owner: dict[str, Any], quiz_id: ObjectId, attempt_id: ObjectId, question_id: str, points: float
) -> ResultResponse:
    await get_owned_quiz(owner["_id"], quiz_id)
    attempt = await get_db()[COL.attempts].find_one(
        {"_id": attempt_id, "quiz_id": quiz_id, "status": "submitted"}
    )
    if attempt is None:
        raise NotFoundError("Attempt not found")
    check_gradable(attempt, question_id, points)

    grades = {**attempt["grades"], question_id: points}
    scores = score_attempt(attempt["questions"], attempt["answers"], grades)
    fields = {
        **scores,
        "grades": grades,
        "passed": scores["percentage"] >= attempt["passing_score"],
    }
    updated = await get_db()[COL.attempts].update_one(
        {"_id": attempt_id, "grades": attempt["grades"]}, {"$set": fields}
    )
    if updated.matched_count == 0:
        raise ConflictError("Someone graded this attempt at the same time. Reload and try again")
    await add_to_quiz_stats(
        quiz_id, scores["percentage"] - attempt["percentage"], new_attempt=False
    )
    await leaderboard_changed(quiz_id)
    return to_result_response({**attempt, **fields}, reveal_key=True)
