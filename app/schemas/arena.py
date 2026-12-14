from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.quizzes import Difficulty

ArenaStatus = Literal["open", "upcoming", "live", "ended"]
ArenaSort = Literal["newest", "popular"]


class ArenaListingUpdate(BaseModel):
    listed: bool


class ArenaAuthor(BaseModel):
    name: str
    username: str


class ArenaQuiz(BaseModel):
    id: str
    title: str
    description: str
    category: str
    tags: list[str]
    difficulty: Difficulty
    question_count: int
    attempts: int
    enrolled: int
    rating: float | None
    author: ArenaAuthor
    status: ArenaStatus
    starts_at: datetime | None
    ends_at: datetime | None
    is_enrolled: bool = False
    is_saved: bool = False
    has_attempted: bool = False


class ArenaPage(BaseModel):
    items: list[ArenaQuiz]
    next_cursor: str | None


class ArenaStats(BaseModel):
    live: int
    upcoming: int
    listed: int


class RatingRequest(BaseModel):
    value: int = Field(ge=1, le=5)
