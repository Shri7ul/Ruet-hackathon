"""Night Watch API entrypoint."""

from __future__ import annotations

import json
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("nightwatch")

app = FastAPI(title="Night Watch")


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request):
    """Temporary skeleton: acknowledge valid JSON objects."""
    raw = await request.body()
    try:
        body = json.loads(raw)
    except Exception:
        return JSONResponse(status_code=400, content={"error": "MALFORMED_JSON"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"error": "MALFORMED_JSON"})
    return {
        "decision": "ACK",
        "reason_codes": ["NONE"],
        "matched_rules": [],
        "actions": [],
    }
