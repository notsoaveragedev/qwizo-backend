from fastapi import APIRouter

from app.controllers import auth, two_factor

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(two_factor.router)
