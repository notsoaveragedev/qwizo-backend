from app.core.collections import COL
from app.core.db import get_db


async def create_indexes() -> None:
    db = get_db()
    await db[COL.users].create_index("email", unique=True)
    await db[COL.users].create_index("username", unique=True)
    await db[COL.sessions].create_index("user_id")
    await db[COL.sessions].create_index("refresh_token_hash", unique=True)
    await db[COL.sessions].create_index("previous_token_hash")
    await db[COL.sessions].create_index("expires_at", expireAfterSeconds=0)
    await db[COL.auth_tokens].create_index([("user_id", 1), ("purpose", 1)])
    await db[COL.auth_tokens].create_index("token_hash")
    await db[COL.auth_tokens].create_index("expires_at", expireAfterSeconds=0)
    await db[COL.rate_limits].create_index("expires_at", expireAfterSeconds=0)
    await db[COL.quizzes].create_index([("owner_id", 1), ("status", 1), ("updated_at", -1)])
    await db[COL.quizzes].create_index([("owner_id", 1), ("updated_at", -1)])
    await db[COL.share_links].create_index("token", unique=True)
    await db[COL.share_links].create_index("quiz_id")
    await db[COL.share_links].create_index("expires_at", expireAfterSeconds=0)
    await db[COL.attempts].create_index([("quiz_id", 1), ("user_id", 1)])
    await db[COL.attempts].create_index([("quiz_id", 1), ("started_at", -1)])
    await db[COL.attempts].create_index(
        [("quiz_id", 1), ("user_id", 1)],
        unique=True,
        partialFilterExpression={"status": "in_progress", "user_id": {"$type": "objectId"}},
        name="one_in_progress_attempt",
    )
    await db[COL.attempts].create_index(
        [
            ("quiz_id", 1),
            ("status", 1),
            ("percentage", -1),
            ("time_taken_ms", 1),
            ("submitted_at", 1),
        ]
    )
    await db[COL.attempts].create_index([("quiz_id", 1), ("status", 1), ("submitted_at", -1)])
    arena = [("arena_listed", 1), ("status", 1), ("visibility", 1)]
    await db[COL.quizzes].create_index([*arena, ("created_at", -1), ("_id", -1)])
    await db[COL.quizzes].create_index([*arena, ("stats.attempts", -1), ("_id", -1)])
    await db[COL.quizzes].create_index(
        [("title", "text"), ("description", "text"), ("tags", "text")]
    )
    for collection in (COL.enrollments, COL.saved_quizzes, COL.ratings):
        await db[collection].create_index([("user_id", 1), ("quiz_id", 1)], unique=True)
