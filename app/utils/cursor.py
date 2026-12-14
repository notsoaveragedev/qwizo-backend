import base64
import binascii
import json
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId

from app.utils.exceptions import BadRequestError


def encode_cursor(value: Any, item_id: ObjectId) -> str:
    raw = json.dumps({"v": value, "id": str(item_id)}, default=str)
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str) -> tuple[Any, ObjectId]:
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return data["v"], ObjectId(data["id"])
    except (binascii.Error, ValueError, KeyError, TypeError, InvalidId) as exc:
        raise BadRequestError("Invalid cursor") from exc
