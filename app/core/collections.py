from enum import StrEnum


class COL(StrEnum):
    users = "users"
    sessions = "sessions"
    auth_tokens = "auth_tokens"
    rate_limits = "rate_limits"
    quizzes = "quizzes"
