from typing import Annotated, Literal

from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from app.core.deps import CurrentUser
from app.schemas.quizzes import (
    MyQuizStats,
    QuizInput,
    QuizResponse,
    QuizSettingsUpdate,
    QuizStatus,
    QuizSummary,
    ShareLinkCreate,
    ShareLinkResponse,
)
from app.services import publishing, share_links
from app.services import quizzes as quiz_service
from app.utils.ids import parse_object_id
from app.utils.pagination import Page, Pagination
from app.utils.responses import SuccessResponse, created_response, success_response

router = APIRouter(prefix="/quizzes", tags=["quizzes"])

StatusAction = Literal["publish", "unpublish", "archive", "restore"]
STATUS_MESSAGES = {
    "publish": "Quiz published",
    "unpublish": "Quiz unpublished",
    "archive": "Quiz archived",
    "restore": "Quiz restored as a draft",
}


@router.post("", status_code=status.HTTP_201_CREATED, response_model=SuccessResponse[QuizResponse])
async def create_quiz(data: QuizInput, user: CurrentUser) -> JSONResponse:
    quiz = await quiz_service.create_quiz(user, data)
    return created_response(quiz, "Quiz created")


@router.get("", response_model=SuccessResponse[Page[QuizSummary]])
async def list_my_quizzes(
    user: CurrentUser,
    pagination: Pagination,
    status: QuizStatus | None = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
) -> JSONResponse:
    page = await quiz_service.list_my_quizzes(user, pagination, status, search)
    return success_response(page)


@router.get("/stats", response_model=SuccessResponse[MyQuizStats])
async def my_quiz_stats(user: CurrentUser) -> JSONResponse:
    return success_response(await quiz_service.my_quiz_stats(user))


@router.get("/{quiz_id}", response_model=SuccessResponse[QuizResponse])
async def get_quiz(quiz_id: str, user: CurrentUser) -> JSONResponse:
    quiz = await quiz_service.get_owned_quiz(user["_id"], parse_object_id(quiz_id))
    return success_response(quiz_service.to_quiz_response(quiz))


@router.put("/{quiz_id}", response_model=SuccessResponse[QuizResponse])
async def replace_quiz(quiz_id: str, data: QuizInput, user: CurrentUser) -> JSONResponse:
    quiz = await quiz_service.replace_quiz(user, parse_object_id(quiz_id), data)
    return success_response(quiz, "Quiz saved")


@router.delete("/{quiz_id}")
async def delete_quiz(quiz_id: str, user: CurrentUser) -> JSONResponse:
    await quiz_service.delete_quiz(user, parse_object_id(quiz_id))
    return success_response(message="Quiz deleted")


@router.post(
    "/{quiz_id}/duplicate",
    status_code=status.HTTP_201_CREATED,
    response_model=SuccessResponse[QuizResponse],
)
async def duplicate_quiz(quiz_id: str, user: CurrentUser) -> JSONResponse:
    quiz = await quiz_service.duplicate_quiz(user, parse_object_id(quiz_id))
    return created_response(quiz, "Quiz duplicated")


@router.patch("/{quiz_id}/settings", response_model=SuccessResponse[QuizResponse])
async def update_quiz_settings(
    quiz_id: str, data: QuizSettingsUpdate, user: CurrentUser
) -> JSONResponse:
    quiz = await quiz_service.update_settings(user, parse_object_id(quiz_id), data)
    return success_response(quiz, "Settings saved")


@router.post(
    "/{quiz_id}/share-links",
    status_code=status.HTTP_201_CREATED,
    response_model=SuccessResponse[ShareLinkResponse],
)
async def create_share_link(quiz_id: str, data: ShareLinkCreate, user: CurrentUser) -> JSONResponse:
    link = await share_links.create_share_link(user, parse_object_id(quiz_id), data.expires_in)
    return created_response(link, "Share link created")


@router.get("/{quiz_id}/share-links", response_model=SuccessResponse[list[ShareLinkResponse]])
async def list_share_links(quiz_id: str, user: CurrentUser) -> JSONResponse:
    return success_response(await share_links.list_share_links(user, parse_object_id(quiz_id)))


@router.delete("/{quiz_id}/share-links/{link_id}")
async def delete_share_link(quiz_id: str, link_id: str, user: CurrentUser) -> JSONResponse:
    await share_links.delete_share_link(user, parse_object_id(quiz_id), parse_object_id(link_id))
    return success_response(message="Share link deleted")


@router.post("/{quiz_id}/{action}", response_model=SuccessResponse[QuizResponse])
async def change_status(quiz_id: str, action: StatusAction, user: CurrentUser) -> JSONResponse:
    quiz = await publishing.change_status(user, parse_object_id(quiz_id), action)
    return success_response(quiz, STATUS_MESSAGES[action])
