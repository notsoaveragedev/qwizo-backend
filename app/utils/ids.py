from bson import ObjectId
from bson.errors import InvalidId

from app.utils.exceptions import NotFoundError


def parse_object_id(value: str) -> ObjectId:
    try:
        return ObjectId(value)
    except InvalidId as exc:
        raise NotFoundError() from exc
