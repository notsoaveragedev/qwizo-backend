from typing import Any

from bson import ObjectId

from app.core.collections import COL
from app.core.db import get_db
from app.schemas.quizzes import QuizResponse
from app.services.questions import quiz_problems
from app.services.quizzes import get_owned_quiz, to_quiz_response, update_if_unchanged
from app.utils.exceptions import BadRequestError, ForbiddenError

TRANSITIONS = {
    "publish": ({"draft"}, "published"),
    "unpublish": ({"published"}, "draft"),
    "archive": ({"draft", "published"}, "archived"),
    "restore": ({"archived"}, "draft"),
}


def check_can_publish(owner: dict[str, Any], quiz: dict[str, Any]) -> None:
    if not owner["is_email_verified"]:
        raise ForbiddenError("Verify your email before publishing")
    problems = quiz_problems(quiz["questions"])
    if problems:
        raise BadRequestError("Fix these before publishing", {"problems": problems})


async def change_status(owner: dict[str, Any], quiz_id: ObjectId, action: str) -> QuizResponse:
    quiz = await get_owned_quiz(owner["_id"], quiz_id)
    allowed_from, new_status = TRANSITIONS[action]
    if quiz["status"] not in allowed_from:
        raise BadRequestError(f"This quiz is {quiz['status']}, so you can't {action} it")
    if action == "publish":
        check_can_publish(owner, quiz)

    fields: dict[str, Any] = {"status": new_status}
    if new_status != "published":
        fields["arena_listed"] = False
    await update_if_unchanged(quiz, fields)
    if new_status != "published":
        await get_db()[COL.share_links].delete_many({"quiz_id": quiz_id})
    return to_quiz_response(await get_owned_quiz(owner["_id"], quiz_id))
