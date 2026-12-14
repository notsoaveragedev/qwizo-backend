from typing import Annotated

from fastapi import APIRouter, Header, status
from fastapi.responses import JSONResponse

from app.core.deps import CurrentUser, Device, OptionalAuth
from app.schemas.attempts import (
    AttemptResponse,
    AttemptSummary,
    GradeRequest,
    ResultResponse,
    SaveAnswersRequest,
    StartAttemptRequest,
)
from app.services import attempts as attempt_service
from app.utils.ids import parse_object_id
from app.utils.pagination import Page, Pagination
from app.utils.responses import SuccessResponse, created_response, success_response

router = APIRouter(tags=["attempts"])

AttemptToken = Annotated[str | None, Header(alias="X-Attempt-Token")]


@router.post(
    "/play/quizzes/{quiz_id}/attempts",
    status_code=status.HTTP_201_CREATED,
    response_model=SuccessResponse[AttemptResponse],
)
async def start_attempt(
    quiz_id: str, data: StartAttemptRequest, auth: OptionalAuth, device: Device
) -> JSONResponse:
    attempt = await attempt_service.start_attempt(parse_object_id(quiz_id), data, auth, device.ip)
    return created_response(attempt, "Good luck!")


@router.get("/attempts/{attempt_id}", response_model=SuccessResponse[AttemptResponse])
async def get_attempt(
    attempt_id: str, auth: OptionalAuth, attempt_token: AttemptToken = None
) -> JSONResponse:
    attempt = await attempt_service.get_attempt_response(
        parse_object_id(attempt_id), auth, attempt_token
    )
    return success_response(attempt)


@router.patch("/attempts/{attempt_id}/answers")
async def save_answers(
    attempt_id: str,
    data: SaveAnswersRequest,
    auth: OptionalAuth,
    attempt_token: AttemptToken = None,
) -> JSONResponse:
    attempt = await attempt_service.get_own_attempt(
        parse_object_id(attempt_id), auth, attempt_token
    )
    await attempt_service.save_answers(attempt, data.answers)
    return success_response(message="Saved")


@router.post("/attempts/{attempt_id}/submit", response_model=SuccessResponse[ResultResponse])
async def submit_attempt(
    attempt_id: str, auth: OptionalAuth, attempt_token: AttemptToken = None
) -> JSONResponse:
    result = await attempt_service.submit_attempt(parse_object_id(attempt_id), auth, attempt_token)
    return success_response(result, "Submitted")


@router.get("/attempts/{attempt_id}/result", response_model=SuccessResponse[ResultResponse])
async def get_result(
    attempt_id: str, auth: OptionalAuth, attempt_token: AttemptToken = None
) -> JSONResponse:
    result = await attempt_service.read_result(parse_object_id(attempt_id), auth, attempt_token)
    return success_response(result)


@router.get("/quizzes/{quiz_id}/attempts", response_model=SuccessResponse[Page[AttemptSummary]])
async def list_quiz_attempts(
    quiz_id: str, user: CurrentUser, pagination: Pagination, needs_review: bool = False
) -> JSONResponse:
    page = await attempt_service.list_quiz_attempts(
        user, parse_object_id(quiz_id), pagination, needs_review
    )
    return success_response(page)


@router.post(
    "/quizzes/{quiz_id}/attempts/{attempt_id}/grade",
    response_model=SuccessResponse[ResultResponse],
)
async def grade_answer(
    quiz_id: str, attempt_id: str, data: GradeRequest, user: CurrentUser
) -> JSONResponse:
    result = await attempt_service.grade_answer(
        user, parse_object_id(quiz_id), parse_object_id(attempt_id), data.question_id, data.points
    )
    return success_response(result, "Graded")
