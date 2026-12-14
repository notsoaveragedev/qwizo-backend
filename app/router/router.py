from fastapi import APIRouter

from app.controllers import (
    arena,
    attempts,
    auth,
    leaderboards,
    media,
    play,
    quizzes,
    two_factor,
    users,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(two_factor.router)
api_router.include_router(users.router)
api_router.include_router(media.router)
api_router.include_router(quizzes.router)
api_router.include_router(play.router)
api_router.include_router(attempts.router)
api_router.include_router(arena.router)
api_router.include_router(leaderboards.router)
