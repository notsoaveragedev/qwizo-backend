from app.core.collections import COL
from app.core.db import get_db


async def create_indexes() -> None:
    db = get_db()
    await db[COL.users].create_index("email", unique=True)
    await db[COL.users].create_index("username", unique=True)
