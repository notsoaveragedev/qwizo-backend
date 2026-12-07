import asyncio
from argon2 import PasswordHasher

_hasher = PasswordHasher()

async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)
