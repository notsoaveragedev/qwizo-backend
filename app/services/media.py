import secrets
from datetime import timedelta
from typing import Any

from app.integrations import storage
from app.schemas.media import ImageType, UploadUrlResponse
from app.services.rate_limits import check_limit

MAX_MEDIA_BYTES = 5 * 1024 * 1024
UPLOAD_LINK_SECONDS = 300
UPLOADS_PER_HOUR = 50
EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}


async def create_upload_url(user: dict[str, Any], content_type: ImageType) -> UploadUrlResponse:
    await check_limit("upload_url", user["_id"], UPLOADS_PER_HOUR, timedelta(hours=1))
    key = f"{storage.MEDIA}/{user['_id']}/{secrets.token_hex(8)}.{EXTENSIONS[content_type]}"
    form = storage.upload_form(key, content_type, MAX_MEDIA_BYTES, UPLOAD_LINK_SECONDS)
    return UploadUrlResponse(
        upload_url=form["url"],
        fields=form["fields"],
        file_url=storage.public_url(key),
        max_bytes=MAX_MEDIA_BYTES,
        expires_in=UPLOAD_LINK_SECONDS,
    )
