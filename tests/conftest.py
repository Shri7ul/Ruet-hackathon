import os

import httpx
import pytest_asyncio

# Keep the suite hermetic and fast even when a local .env has a real key.
os.environ["NIGHTWATCH_DISABLE_LLM"] = "1"

from app.main import app, reset_state  # noqa: E402


@pytest_asyncio.fixture
async def client():
    reset_state()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    reset_state()
