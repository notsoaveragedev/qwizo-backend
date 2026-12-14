from datetime import datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, Field, model_validator

QuestionType = Literal["mcq", "multiple-select", "true-false", "short-answer", "descriptive"]
QuizStatus = Literal["draft", "published", "archived"]
Visibility = Literal["public", "unlisted", "private"]
Difficulty = Literal["easy", "medium", "hard"]


def new_id() -> str:
    return uuid4().hex[:12]


class Option(BaseModel):
    id: str = Field(default_factory=new_id, min_length=1, max_length=40)
    text: str = Field(min_length=1, max_length=500)


class Question(BaseModel):
    id: str = Field(default_factory=new_id, min_length=1, max_length=40)
    type: QuestionType
    text: str = Field(min_length=1, max_length=1000)
    image_url: str | None = Field(default=None, max_length=300)
    options: list[Option] = Field(default=[], max_length=8)
    correct_answers: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default=[], max_length=8
    )
    points: int = Field(default=1, ge=1, le=100)
    explanation: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def unique_ids(self) -> "Question":
        option_ids = [option.id for option in self.options]
        if len(set(option_ids)) != len(option_ids):
            raise ValueError("Option ids must be different")
        if len(set(self.correct_answers)) != len(self.correct_answers):
            raise ValueError("The same correct answer is listed twice")
        return self


class QuizInput(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    questions: list[Question] = Field(default=[], max_length=200)

    @model_validator(mode="after")
    def unique_question_ids(self) -> "QuizInput":
        ids = [question.id for question in self.questions]
        if len(set(ids)) != len(ids):
            raise ValueError("Question ids must be different")
        return self


class TimeLimit(BaseModel):
    enabled: bool = False
    total_minutes: int = Field(default=15, ge=1, le=180)


class QuizSettings(BaseModel):
    passing_score: int = Field(default=60, ge=0, le=100)
    shuffle_questions: bool = False
    shuffle_options: bool = False
    show_answers: bool = True
    allow_retake: bool = True
    max_attempts: int = Field(default=3, ge=1, le=99)
    time_limit: TimeLimit = TimeLimit()


class Schedule(BaseModel):
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def ends_after_start(self) -> "Schedule":
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self


class QuizSettingsUpdate(BaseModel):
    category: str | None = Field(default=None, max_length=40)
    tags: list[Annotated[str, Field(min_length=1, max_length=30)]] | None = Field(
        default=None, max_length=10
    )
    difficulty: Difficulty | None = None
    visibility: Visibility | None = None
    settings: QuizSettings | None = None
    schedule: Schedule | None = None


class QuizStats(BaseModel):
    attempts: int = 0
    avg_score: float = 0
    views: int = 0
    saves: int = 0


class QuizResponse(BaseModel):
    id: str
    title: str
    description: str
    status: QuizStatus
    visibility: Visibility
    category: str
    tags: list[str]
    difficulty: Difficulty
    questions: list[Question]
    settings: QuizSettings
    schedule: Schedule
    stats: QuizStats
    arena_listed: bool
    created_at: datetime
    updated_at: datetime


class QuizSummary(BaseModel):
    id: str
    title: str
    status: QuizStatus
    category: str
    difficulty: Difficulty
    question_count: int
    stats: QuizStats
    updated_at: datetime


class MyQuizStats(BaseModel):
    total: int = 0
    published: int = 0
    drafts: int = 0
    total_attempts: int = 0
    total_views: int = 0
    total_saves: int = 0


class ShareLinkCreate(BaseModel):
    expires_in: Literal["never", "1h", "24h", "7d", "30d"] = "7d"


class ShareLinkResponse(BaseModel):
    id: str
    token: str
    url: str
    expires_at: datetime | None
    created_at: datetime


class PlayerQuizResponse(BaseModel):
    id: str
    title: str
    description: str
    category: str
    difficulty: Difficulty
    question_count: int
    passing_score: int
    time_limit_minutes: int | None
    max_attempts: int
    author_name: str
    schedule: Schedule
