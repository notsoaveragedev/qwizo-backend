import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Iterator
from typing import IO

import httpx
import pytest
import socketio
from httpx import AsyncClient

from tests.helpers import signed_in
from tests.test_attempts import published
from tests.test_quizzes import mcq


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


PORT = free_port()
SERVER = f"http://127.0.0.1:{PORT}"


def wait_until_ready(process: subprocess.Popen, log: IO[bytes]) -> None:
    for _ in range(100):
        if process.poll() is not None:
            log.seek(0)
            pytest.fail(f"server exited: {log.read().decode()[-2000:]}")
        try:
            if httpx.get(f"{SERVER}/ready").status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.1)
    pytest.fail("server did not become ready in 10 seconds")


@pytest.fixture(scope="module")
def live_server() -> Iterator[str]:
    env = {**os.environ, "SMTP_PASSWORD": ""}
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--port", str(PORT)],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            wait_until_ready(process, log)
            yield SERVER
        finally:
            process.terminate()
            process.wait()


@pytest.fixture
async def browser(live_server: str) -> AsyncIterator[socketio.AsyncClient]:
    sio = socketio.AsyncClient()
    await sio.connect(live_server, transports=["websocket"])
    yield sio
    await sio.disconnect()


async def play_on_server(server: str, quiz_id: str, player: dict[str, str]) -> None:
    async with AsyncClient(base_url=server, headers=player) as api:
        res = await api.post(f"/api/v1/play/quizzes/{quiz_id}/attempts", json={})
        attempt_id = res.json()["data"]["id"]
        await api.post(f"/api/v1/attempts/{attempt_id}/submit")


async def test_a_submit_reaches_everyone_watching_the_leaderboard(
    client: AsyncClient, live_server: str, browser: socketio.AsyncClient
) -> None:
    quiz, _ = await published(client, [mcq()])
    updates: asyncio.Queue = asyncio.Queue()
    browser.on("leaderboard:update", updates.put_nowait)

    joined = await browser.call("leaderboard:join", {"quiz_id": quiz["id"]})
    await play_on_server(live_server, quiz["id"], await signed_in(client, "player"))

    assert joined == {"ok": True}
    event = await asyncio.wait_for(updates.get(), timeout=5)
    assert event == {"quiz_id": quiz["id"]}


async def test_private_or_unknown_quiz_cannot_be_joined(
    client: AsyncClient, browser: socketio.AsyncClient
) -> None:
    quiz, _ = await published(client, [mcq()], visibility="private")

    private = await browser.call("leaderboard:join", {"quiz_id": quiz["id"]})
    unknown = await browser.call("leaderboard:join", {"quiz_id": "6734f1c2a9b8e7d6c5b4a321"})
    not_a_dict = await browser.call("leaderboard:join", "hello")

    assert private == unknown == not_a_dict == {"ok": False}


async def test_bad_token_is_refused(live_server: str) -> None:
    refused = socketio.AsyncClient()

    with pytest.raises(socketio.exceptions.ConnectionError):
        await refused.connect(live_server, transports=["websocket"], auth={"token": "nope"})
