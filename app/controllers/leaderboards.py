from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.core.deps import CurrentUser, OptionalAuth
from app.schemas.leaderboards import (
    Analytics,
    DashboardStats,
    LeaderboardResponse,
    RecentAttempt,
)
from app.services import analytics, leaderboards
from app.utils.ids import parse_object_id
from app.utils.responses import SuccessResponse, success_response

router = APIRouter(tags=["leaderboards & analytics"])


@router.get(
    "/play/quizzes/{quiz_id}/leaderboard", response_model=SuccessResponse[LeaderboardResponse]
)
async def get_leaderboard(
    quiz_id: str,
    viewer: OptionalAuth,
    share: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> JSONResponse:
    board = await leaderboards.get_leaderboard(parse_object_id(quiz_id), share, viewer, limit)
    return success_response(board)


@router.get("/dashboard/stats", response_model=SuccessResponse[DashboardStats])
async def dashboard_stats(user: CurrentUser) -> JSONResponse:
    return success_response(await analytics.dashboard_stats(user))


@router.get("/dashboard/recent", response_model=SuccessResponse[list[RecentAttempt]])
async def recent_attempts(user: CurrentUser) -> JSONResponse:
    return success_response(await analytics.recent_attempts(user))


@router.get("/analytics", response_model=SuccessResponse[Analytics])
async def get_analytics(
    user: CurrentUser,
    quiz_id: str | None = None,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    tz: Annotated[str, Query(max_length=64)] = "UTC",
) -> JSONResponse:
    quiz_object_id = parse_object_id(quiz_id) if quiz_id else None
    return success_response(await analytics.quiz_analytics(user, quiz_object_id, days, tz))
