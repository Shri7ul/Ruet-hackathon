"""Shared helpers: missing sentinel, path access, timestamps, hashing."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any


class _Missing:
    __slots__ = ()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "MISSING"

    def __bool__(self) -> bool:
        return False


MISSING = _Missing()

TS_FORMAT = "%Y-%m-%dT%H:%M:%S+06:00"


def parse_ts(value: str) -> datetime:
    """Parse a validated Bangladesh timestamp (naive, wall clock +06:00)."""
    return datetime.strptime(value, TS_FORMAT)


def parse_date(value: str) -> date:
    return date.fromisoformat(value)


def get_path(obj: Any, path: str) -> Any:
    """Dotted-path lookup. Absent, non-dict traversal, or null -> MISSING.

    An empty string is present. Lists are not addressable.
    """
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict):
            return MISSING
        if part not in cur:
            return MISSING
        cur = cur[part]
        if cur is None:
            return MISSING
    return cur


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def type_tag(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if is_number(value):
        return "number"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    if value is None:
        return "null"
    return type(value).__name__


def same_value(a: Any, b: Any) -> bool:
    """Type-strict equality (JSON types; booleans are not numbers)."""
    if type_tag(a) != type_tag(b):
        return False
    if isinstance(a, bool):
        return a is b
    return a == b


def in_window(past: datetime, now: datetime, minutes: int) -> bool:
    """Inclusive [now - W minutes, now]."""
    delta = (now - past).total_seconds()
    return 0 <= delta <= minutes * 60


def minutes_since(past: datetime, now: datetime) -> int:
    return int((now - past).total_seconds() // 60)


def canonical_json(event: dict) -> str:
    """Canonical payload for idempotency, ignoring top-level received_at."""
    payload = {k: v for k, v in event.items() if k != "received_at"}
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def payload_hash(event: dict) -> str:
    return hashlib.sha256(canonical_json(event).encode("utf-8")).hexdigest()
