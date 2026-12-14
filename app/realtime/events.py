from typing import Any

from app.realtime.server import quiz_room, sio


async def leaderboard_changed(quiz_id: Any) -> None:
    await sio.emit("leaderboard:update", {"quiz_id": str(quiz_id)}, room=quiz_room(quiz_id))
