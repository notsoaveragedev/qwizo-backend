from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.core.deps import CurrentUser, OptionalAuth
from app.schemas.arena import (
    ArenaListingUpdate,
    ArenaPage,
    ArenaQuiz,
    ArenaSort,
    ArenaStats,
    ArenaStatus,
    RatingRequest,
)
from app.services import arena
from app.utils.ids import parse_object_id
from app.utils.responses import SuccessResponse, success_response

router = APIRouter(tags=["arena"])


@router.get("/arena", response_model=SuccessResponse[ArenaPage])
async def list_arena(
    viewer: OptionalAuth,
    search: Annotated[str | None, Query(max_length=100)] = None,
    category: Annotated[str | None, Query(max_length=40)] = None,
    status: ArenaStatus | None = None,
    sort: ArenaSort = "newest",
    cursor: Annotated[str | None, Query(max_length=500)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 12,
) -> JSONResponse:
    page = await arena.list_arena(viewer, search, category, status, sort, cursor, limit)
    return success_response(page)


@router.get("/arena/stats", response_model=SuccessResponse[ArenaStats])
async def arena_stats() -> JSONResponse:
    return success_response(await arena.arena_stats())


@router.get("/arena/saved", response_model=SuccessResponse[list[ArenaQuiz]])
async def list_saved(user: CurrentUser) -> JSONResponse:
    return success_response(await arena.list_saved(user))


@router.patch("/quizzes/{quiz_id}/arena")
async def set_listed(quiz_id: str, data: ArenaListingUpdate, user: CurrentUser) -> JSONResponse:
    await arena.set_listed(user, parse_object_id(quiz_id), data.listed)
    return success_response(message="Listed in the arena" if data.listed else "Removed from arena")


@router.post("/arena/{quiz_id}/enroll")
async def enroll(quiz_id: str, user: CurrentUser) -> JSONResponse:
    await arena.enroll(user, parse_object_id(quiz_id))
    return success_response(message="You're enrolled. We'll tell you when it starts")


@router.delete("/arena/{quiz_id}/enroll")
async def unenroll(quiz_id: str, user: CurrentUser) -> JSONResponse:
    await arena.unenroll(user, parse_object_id(quiz_id))
    return success_response(message="Enrollment cancelled")


@router.post("/arena/{quiz_id}/save")
async def save(quiz_id: str, user: CurrentUser) -> JSONResponse:
    await arena.save(user, parse_object_id(quiz_id))
    return success_response(message="Saved")


@router.delete("/arena/{quiz_id}/save")
async def unsave(quiz_id: str, user: CurrentUser) -> JSONResponse:
    await arena.unsave(user, parse_object_id(quiz_id))
    return success_response(message="Removed from saved")


@router.post("/arena/{quiz_id}/rating")
async def rate(quiz_id: str, data: RatingRequest, user: CurrentUser) -> JSONResponse:
    await arena.rate(user, parse_object_id(quiz_id), data.value)
    return success_response(message="Thanks for rating")
