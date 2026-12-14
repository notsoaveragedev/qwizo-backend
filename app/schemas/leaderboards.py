from datetime import datetime

from pydantic import BaseModel


class LeaderboardEntry(BaseModel):
    rank: int
    player_name: str
    percentage: float
    time_taken_seconds: int
    is_you: bool = False


class LeaderboardResponse(BaseModel):
    entries: list[LeaderboardEntry]
    players: int
    you: LeaderboardEntry | None


class DashboardStats(BaseModel):
    quizzes: int
    published: int
    attempts: int
    avg_score: float
    attempts_this_week: int
    attempts_last_week: int


class RecentAttempt(BaseModel):
    quiz_id: str
    quiz_title: str
    player_name: str
    percentage: float
    submitted_at: datetime


class ScoreBucket(BaseModel):
    range: str
    count: int


class DayCount(BaseModel):
    date: str
    count: int


class TopQuiz(BaseModel):
    id: str
    title: str
    attempts: int
    avg_score: float


class Analytics(BaseModel):
    started: int
    completed: int
    completion_rate: float
    score_distribution: list[ScoreBucket]
    attempts_per_day: list[DayCount]
    top_quizzes: list[TopQuiz]
