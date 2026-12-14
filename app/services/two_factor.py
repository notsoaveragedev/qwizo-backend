import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import pyotp
from bson import ObjectId
from pymongo import ReturnDocument

from app.core.collections import COL
from app.core.db import get_db
from app.core.security import decrypt_secret, encrypt_secret, hash_token, verify_password
from app.schemas.auth import RecoveryCodesResponse, TwoFactorSetupResponse
from app.utils.exceptions import BadRequestError, ConflictError, TooManyRequestsError

ISSUER = "qwizo"
RECOVERY_CODE_COUNT = 10
MAX_ATTEMPTS = 5
LOCKOUT = timedelta(minutes=15)
LOCKED_MESSAGE = "Too many wrong codes. Try again in 15 minutes"


def is_enabled(user: dict[str, Any]) -> bool:
    return bool(user.get("two_factor", {}).get("enabled"))


def new_recovery_codes() -> list[str]:
    return [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(RECOVERY_CODE_COUNT)]


def hash_codes(codes: list[str]) -> list[str]:
    return [hash_token(code) for code in codes]


def matching_time_step(secret: str, code: str) -> int | None:
    totp = pyotp.TOTP(secret)
    now = datetime.now(UTC)
    for offset in (-1, 0, 1):
        moment = now + timedelta(seconds=offset * totp.interval)
        if hmac.compare_digest(totp.at(moment), code):
            return totp.timecode(moment)
    return None


async def use_totp_code(user_id: ObjectId, secret: str, code: str) -> bool:
    step = matching_time_step(secret, code)
    if step is None:
        return False
    result = await get_db()[COL.users].update_one(
        {"_id": user_id, "two_factor.last_used_step": {"$not": {"$gte": step}}},
        {"$set": {"two_factor.last_used_step": step}},
    )
    return result.modified_count == 1


async def use_recovery_code(user_id: ObjectId, code: str) -> bool:
    code_hash = hash_token(code)
    result = await get_db()[COL.users].update_one(
        {"_id": user_id, "two_factor.recovery_code_hashes": code_hash},
        {"$pull": {"two_factor.recovery_code_hashes": code_hash}},
    )
    return result.modified_count == 1


async def check_code(user: dict[str, Any], code: str) -> bool:
    if not is_enabled(user):
        return False
    if "-" in code:
        return await use_recovery_code(user["_id"], code)
    return await use_totp_code(user["_id"], decrypt_secret(user["two_factor"]["secret"]), code)


async def lock(user_id: ObjectId) -> None:
    locked_until = datetime.now(UTC) + LOCKOUT
    await get_db()[COL.users].update_one(
        {"_id": user_id},
        {"$set": {"two_factor.attempts": 0, "two_factor.locked_until": locked_until}},
    )


async def count_attempt(user_id: ObjectId) -> None:
    user = await get_db()[COL.users].find_one_and_update(
        {"_id": user_id, "two_factor.locked_until": {"$not": {"$gt": datetime.now(UTC)}}},
        {"$inc": {"two_factor.attempts": 1}},
        projection={"two_factor.attempts": 1},
        return_document=ReturnDocument.AFTER,
    )
    if user is None:
        raise TooManyRequestsError(LOCKED_MESSAGE)
    if user["two_factor"]["attempts"] > MAX_ATTEMPTS:
        await lock(user_id)
        raise TooManyRequestsError(LOCKED_MESSAGE)


async def clear_attempts(user_id: ObjectId) -> None:
    await get_db()[COL.users].update_one({"_id": user_id}, {"$set": {"two_factor.attempts": 0}})


async def start_setup(user: dict[str, Any]) -> TwoFactorSetupResponse:
    if is_enabled(user):
        raise ConflictError("Two-factor authentication is already on")

    secret = pyotp.random_base32()
    await get_db()[COL.users].update_one(
        {"_id": user["_id"]}, {"$set": {"two_factor.pending_secret": encrypt_secret(secret)}}
    )
    uri = pyotp.TOTP(secret).provisioning_uri(name=user["email"], issuer_name=ISSUER)
    return TwoFactorSetupResponse(secret=secret, otpauth_uri=uri)


async def enable(user: dict[str, Any], code: str) -> RecoveryCodesResponse:
    if is_enabled(user):
        raise ConflictError("Two-factor authentication is already on")
    pending = user.get("two_factor", {}).get("pending_secret")
    if pending is None:
        raise BadRequestError("Start the setup first")

    await count_attempt(user["_id"])
    if not await use_totp_code(user["_id"], decrypt_secret(pending), code):
        raise BadRequestError("Wrong code", {"field": "code"})
    await clear_attempts(user["_id"])

    codes = new_recovery_codes()
    await get_db()[COL.users].update_one(
        {"_id": user["_id"]},
        {
            "$set": {
                "two_factor.enabled": True,
                "two_factor.secret": pending,
                "two_factor.recovery_code_hashes": hash_codes(codes),
            },
            "$unset": {"two_factor.pending_secret": ""},
        },
    )
    return RecoveryCodesResponse(recovery_codes=codes)


async def confirm(user: dict[str, Any], code: str, password: str | None = None) -> None:
    if not is_enabled(user):
        raise BadRequestError("Two-factor authentication is off")
    await count_attempt(user["_id"])
    if password is not None and not await verify_password(password, user["password_hash"]):
        raise BadRequestError("Wrong password", {"field": "password"})
    if not await check_code(user, code):
        raise BadRequestError("Wrong code", {"field": "code"})
    await clear_attempts(user["_id"])


async def disable(user: dict[str, Any], password: str, code: str) -> None:
    await confirm(user, code, password)
    await get_db()[COL.users].update_one({"_id": user["_id"]}, {"$unset": {"two_factor": ""}})


async def regenerate_recovery_codes(user: dict[str, Any], code: str) -> RecoveryCodesResponse:
    await confirm(user, code)
    codes = new_recovery_codes()
    await get_db()[COL.users].update_one(
        {"_id": user["_id"]}, {"$set": {"two_factor.recovery_code_hashes": hash_codes(codes)}}
    )
    return RecoveryCodesResponse(recovery_codes=codes)
