import asyncio
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config

from app.core.config import get_settings

AVATARS = "avatars"
MEDIA = "media"
EXPORTS = "exports"
CACHE_FOREVER = "public, max-age=31536000, immutable"
NO_CACHE = "private, no-store"


@lru_cache
def s3_client() -> Any:
    settings = get_settings()
    return boto3.client(
        "s3",
        region_name=settings.aws_region,
        aws_access_key_id=settings.aws_access_key_id.get_secret_value(),
        aws_secret_access_key=settings.aws_secret_access_key.get_secret_value(),
        endpoint_url=f"https://s3.{settings.aws_region}.amazonaws.com",
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "virtual"},
            connect_timeout=5,
            read_timeout=10,
        ),
    )


def public_url(key: str) -> str:
    settings = get_settings()
    return f"https://{settings.s3_bucket}.s3.{settings.aws_region}.amazonaws.com/{key}"


def key_from_url(url: str) -> str | None:
    base = public_url("")
    return url.removeprefix(base) if url.startswith(base) else None


async def save_file(
    key: str, content: bytes, content_type: str, cache_control: str = CACHE_FOREVER
) -> None:
    await asyncio.to_thread(
        s3_client().put_object,
        Bucket=get_settings().s3_bucket,
        Key=key,
        Body=content,
        ContentType=content_type,
        CacheControl=cache_control,
    )


async def delete_file(key: str) -> None:
    await asyncio.to_thread(s3_client().delete_object, Bucket=get_settings().s3_bucket, Key=key)


async def delete_public_file(url: str) -> None:
    key = key_from_url(url)
    if key is not None:
        await delete_file(key)


def download_url(key: str, filename: str, expires_in: int) -> str:
    return s3_client().generate_presigned_url(
        "get_object",
        Params={
            "Bucket": get_settings().s3_bucket,
            "Key": key,
            "ResponseContentDisposition": f'attachment; filename="{filename}"',
        },
        ExpiresIn=expires_in,
    )


def upload_form(key: str, content_type: str, max_bytes: int, expires_in: int) -> dict[str, Any]:
    return s3_client().generate_presigned_post(
        Bucket=get_settings().s3_bucket,
        Key=key,
        Fields={"Content-Type": content_type, "Cache-Control": CACHE_FOREVER},
        Conditions=[
            {"Content-Type": content_type},
            {"Cache-Control": CACHE_FOREVER},
            ["content-length-range", 1, max_bytes],
        ],
        ExpiresIn=expires_in,
    )
