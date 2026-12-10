import httpx
import pytest_asyncio

from app.main import app, reset_state


@pytest_asyncio.fixture
async def client():
    reset_state()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    reset_state()
