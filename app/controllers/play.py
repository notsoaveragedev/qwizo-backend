from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.schemas.quizzes import PlayerQuizResponse
from app.services import play
from app.utils.ids import parse_object_id
from app.utils.responses import SuccessResponse, success_response

router = APIRouter(prefix="/play", tags=["play"])


@router.get("/share/{token}", response_model=SuccessResponse[PlayerQuizResponse])
async def open_share_link(token: str) -> JSONResponse:
    quiz = await play.get_quiz_by_share_token(token)
    return success_response(await play.open_quiz(quiz))


@router.get("/quizzes/{quiz_id}", response_model=SuccessResponse[PlayerQuizResponse])
async def open_public_quiz(quiz_id: str, share: str | None = None) -> JSONResponse:
    link = await play.find_valid_share_link(share)
    quiz = await play.get_playable_quiz(parse_object_id(quiz_id), link)
    return success_response(await play.open_quiz(quiz))
