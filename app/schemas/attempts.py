from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.quizzes import Option, QuestionType

Answer = Annotated[list[Annotated[str, Field(max_length=5000)]], Field(max_length=8)]
AttemptStatus = Literal["in_progress", "submitted"]


class StartAttemptRequest(BaseModel):
    share_token: str | None = Field(default=None, max_length=200)
    guest_name: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)] | None
    ) = None


class PlayerQuestion(BaseModel):
    id: str
    type: QuestionType
    text: str
    image_url: str | None = None
    options: list[Option]
    points: int


class AttemptResponse(BaseModel):
    id: str
    quiz_id: str
    status: AttemptStatus
    questions: list[PlayerQuestion]
    answers: dict[str, Answer]
    started_at: datetime
    deadline_at: datetime | None
    attempt_token: str | None = None


class SaveAnswersRequest(BaseModel):
    answers: dict[str, Answer] = Field(max_length=200)


class QuestionReview(BaseModel):
    question_id: str
    text: str
    your_answer: Answer
    is_correct: bool | None
    correct_answers: list[str] | None
    explanation: str | None


class ResultResponse(BaseModel):
    attempt_id: str
    score: float
    max_score: float
    percentage: float
    correct: int
    wrong: int
    pending_review: int
    passed: bool
    time_taken_seconds: int
    review: list[QuestionReview] | None


class GradeRequest(BaseModel):
    question_id: str = Field(min_length=1, max_length=40)
    points: float = Field(ge=0)


class AttemptSummary(BaseModel):
    id: str
    player_name: str
    status: AttemptStatus
    percentage: float | None
    pending_review: int
    started_at: datetime
    submitted_at: datetime | None
