"""Night Watch HTTP API."""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .common import payload_hash
from .env import load_dotenv
from .session import Session, create_session
from .validation import MONEY, ValidationError, validate_event

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("nightwatch")

SESSIONS: dict[str, Session] = {}


def reset_state() -> None:
    """Test helper: forget every session."""
    SESSIONS.clear()


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info("Night Watch starting")
    yield
    logger.info("Night Watch stopping")


app = FastAPI(title="Night Watch", lifespan=lifespan)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code})


@app.post("/decide")
async def decide(request: Request):
    raw = await request.body()
    try:
        body = json.loads(raw)
    except Exception:
        return _error(400, "MALFORMED_JSON")
    if not isinstance(body, dict):
        return _error(400, "MALFORMED_JSON")

    try:
        event = validate_event(body)
    except ValidationError as exc:
        return _error(exc.status, exc.code)

    session_id = event["session_id"]
    event_type = event["type"]
    session = SESSIONS.get(session_id)

    if event_type == "SESSION_START" and session is None:
        session = create_session(session_id, event)
        SESSIONS[session_id] = session
        try:
            status, response = await session.start(event, payload_hash(event))
        except Exception:  # pragma: no cover - defensive
            logger.exception("SESSION_START failed")
            return _error(500, "INTERNAL")
        return JSONResponse(status_code=status, content=response)

    if session is None:
        return _error(400, "UNKNOWN_SESSION")

    # Account membership is checked before ordering and changes no state.
    if event_type in MONEY:
        if event["account_id"] not in session.accounts:
            return _error(400, "UNKNOWN_ACCOUNT")
    if event_type == "TRANSFER" and event.get("rail") == "INTERNAL":
        counterparty = event.get("counterparty") or {}
        if counterparty.get("account_id") not in session.accounts:
            return _error(400, "UNKNOWN_ACCOUNT")

    try:
        status, response = await session.handle(event, payload_hash(event))
    except Exception:  # pragma: no cover - defensive
        logger.exception("decide failed for seq %s", event.get("seq"))
        return _error(500, "INTERNAL")
    return JSONResponse(status_code=status, content=response)
