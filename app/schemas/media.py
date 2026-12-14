from typing import Literal

from pydantic import BaseModel

ImageType = Literal["image/png", "image/jpeg", "image/webp", "image/gif"]


class UploadUrlRequest(BaseModel):
    content_type: ImageType


class UploadUrlResponse(BaseModel):
    upload_url: str
    fields: dict[str, str]
    file_url: str
    max_bytes: int
    expires_in: int
