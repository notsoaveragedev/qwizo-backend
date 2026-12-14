import secrets
from typing import Any

from app.integrations import storage
from app.schemas.media import ImageType, UploadUrlResponse

MAX_MEDIA_BYTES = 5 * 1024 * 1024
UPLOAD_LINK_SECONDS = 300
EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}


def create_upload_url(user: dict[str, Any], content_type: ImageType) -> UploadUrlResponse:
    key = f"{storage.MEDIA}/{user['_id']}/{secrets.token_hex(8)}.{EXTENSIONS[content_type]}"
    form = storage.upload_form(key, content_type, MAX_MEDIA_BYTES, UPLOAD_LINK_SECONDS)
    return UploadUrlResponse(
        upload_url=form["url"],
        fields=form["fields"],
        file_url=storage.public_url(key),
        max_bytes=MAX_MEDIA_BYTES,
        expires_in=UPLOAD_LINK_SECONDS,
    )
