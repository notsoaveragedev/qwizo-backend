import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.controllers import health
from app.core.db import connect_mongo
from app.router.router import api_router
from app.core.config import get_settings
from app.utils.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.middleware import RequestContextMiddleware

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from app.core.db import close_mongo, connect_mongo
from app.core.indexes import create_indexes


setup_logging()
settings = get_settings()
show_docs = not settings.is_production

@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    await connect_mongo()
    await create_indexes()
    yield
    await close_mongo()

app = FastAPI(
    title="Qwizo",
    lifespan=lifespan,
    version="0.1.0",
    docs_url="/docs" if show_docs else None,
    redoc_url="/redoc" if show_docs else None,
    openapi_url="/openapi.json" if show_docs else None,
    description="Qwizo is a platform that allows users to create and share quizzes with others. Users can create quizzes on any topic, and share them with friends or the public. Users can also take quizzes created by others, and see how they rank against other users."
)

app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)
register_exception_handlers(app)
app.include_router(health.router)
app.include_router(api_router,prefix="/api/v1")

if __name__ == "__main__":
    uvicorn.run("main:app", reload=not settings.is_production,port=settings.port,host="0.0.0.0")