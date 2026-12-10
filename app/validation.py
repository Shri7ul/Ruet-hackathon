"""Request validation for /decide.

Validation order follows the problem statement exactly. A ValidationError carries
the HTTP status and error code. Invalid events must not touch session state.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from .common import TS_FORMAT

EVENT_TYPES = {
    "ANALYST_VERDICT",
    "BENEFICIARY_ADD",
    "BILL_PAY",
    "CARD_TXN",
    "DEVICE_CHANGE",
    "LOGIN",
    "MFS_CASHOUT",
    "PASSWORD_RESET",
    "REMITTANCE_IN",
    "RULES_UPDATE",
    "SALARY_CREDIT",
    "SESSION_END",
    "SESSION_START",
    "SIM_SWAP",
    "TRANSFER",
}

MONEY_OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY = MONEY_OUT | MONEY_IN

SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}
RAILS = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
ENTRY_MODES = {"ONLINE", "POS"}
VERDICTS = {"FRAUD", "LEGIT"}
DECISIONS = {"APPROVE", "HOLD", "DECLINE"}
REASONS = {
    "ACCOUNT_TAKEOVER",
    "MULE_ACTIVITY",
    "SOCIAL_ENGINEERING_SCAM",
    "CARD_TESTING",
    "DORMANT_REACTIVATION",
    "NONE",
}

_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ValidationError(Exception):
    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _missing() -> None:
    raise ValidationError("MISSING_FIELD")


def _invalid() -> None:
    raise ValidationError("INVALID_FIELD")


def _required(obj: dict, key: str) -> Any:
    if key not in obj or obj[key] is None:
        _missing()
    return obj[key]


def _str(obj: dict, key: str) -> str:
    value = _required(obj, key)
    if not isinstance(value, str):
        _invalid()
    return value


def _int(obj: dict, key: str, minimum: int | None = None) -> int:
    value = _required(obj, key)
    if isinstance(value, bool) or not isinstance(value, int):
        _invalid()
    if minimum is not None and value < minimum:
        _invalid()
    return value


def _bool(obj: dict, key: str) -> bool:
    value = _required(obj, key)
    if not isinstance(value, bool):
        _invalid()
    return value


def _dict(obj: dict, key: str) -> dict:
    value = _required(obj, key)
    if not isinstance(value, dict):
        _invalid()
    return value


def _list(obj: dict, key: str) -> list:
    value = _required(obj, key)
    if not isinstance(value, list):
        _invalid()
    return value


def is_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not _TS_RE.match(value):
        return False
    try:
        datetime.strptime(value, TS_FORMAT)
    except ValueError:
        return False
    return True


def is_date(value: Any) -> bool:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _optional_memo(obj: dict) -> None:
    if "memo" in obj and obj["memo"] is not None and not isinstance(obj["memo"], str):
        _invalid()


def _validate_customer(obj: dict) -> None:
    if not isinstance(obj, dict):
        _invalid()
    _str(obj, "id")
    segment = _str(obj, "segment")
    if segment not in SEGMENTS:
        _invalid()
    age_band = _str(obj, "age_band")
    if age_band not in AGE_BANDS:
        _invalid()
    _int(obj, "account_age_days", 0)
    _int(obj, "last_active_days", 0)
    _int(obj, "avg_monthly_out", 0)
    _str(obj, "home_geo")


def _validate_counterparty(obj: dict) -> None:
    if not isinstance(obj, dict):
        _invalid()
    _str(obj, "account_id")
    _str(obj, "bank")
    _str(obj, "name")
    if "first_seen" not in obj:
        _missing()
    first_seen = obj["first_seen"]
    if first_seen is not None and not is_date(first_seen):
        _invalid()


def _validate_beneficiary(obj: dict) -> None:
    if not isinstance(obj, dict):
        _invalid()
    _str(obj, "account_id")
    _str(obj, "bank")
    _str(obj, "name")


def _validate_merchant(obj: dict) -> None:
    if not isinstance(obj, dict):
        _invalid()
    _str(obj, "id")
    _str(obj, "category")
    _str(obj, "country")


def _validate_ruleset(obj: dict) -> None:
    if not isinstance(obj, dict):
        _invalid()
    _str(obj, "version")
    default = _dict(obj, "default")
    decision = _str(default, "decision")
    if decision not in DECISIONS:
        _invalid()
    reason = _str(default, "reason")
    if reason not in REASONS:
        _invalid()
    rules = _list(obj, "rules")
    for rule in rules:
        if not isinstance(rule, dict):
            _invalid()
        _str(rule, "id")
        _int(rule, "priority")
        _bool(rule, "enabled")
        _str(rule, "text")


def _validate_config(obj: dict) -> None:
    if not isinstance(obj, dict):
        _invalid()
    night_start = _str(obj, "night_start")
    if not is_timestamp(night_start):
        _invalid()
    night_end = _str(obj, "night_end")
    if not is_timestamp(night_end):
        _invalid()
    _int(obj, "hold_capacity_per_hour", 0)
    _int(obj, "gap_timeout_ms", 0)
    accounts = _list(obj, "accounts")
    for account in accounts:
        if not isinstance(account, dict):
            _invalid()
        _str(account, "account_id")
        _str(account, "customer_id")
        _int(account, "balance", 0)
    _validate_ruleset(_dict(obj, "rules"))


def _validate_type_fields(event: dict, event_type: str) -> None:
    if event_type == "ANALYST_VERDICT":
        _int(event, "ref_seq", 1)
        verdict = _str(event, "verdict")
        if verdict not in VERDICTS:
            _invalid()
    elif event_type == "BENEFICIARY_ADD":
        _validate_customer(_dict(event, "customer"))
        _validate_beneficiary(_dict(event, "beneficiary"))
    elif event_type == "BILL_PAY":
        _validate_customer(_dict(event, "customer"))
        _str(event, "account_id")
        _int(event, "amount", 1)
        _str(event, "biller_category")
    elif event_type == "CARD_TXN":
        _validate_customer(_dict(event, "customer"))
        _str(event, "account_id")
        _int(event, "amount", 1)
        _str(event, "card_id")
        _validate_merchant(_dict(event, "merchant"))
        entry_mode = _str(event, "entry_mode")
        if entry_mode not in ENTRY_MODES:
            _invalid()
    elif event_type == "DEVICE_CHANGE":
        _validate_customer(_dict(event, "customer"))
        _str(event, "old_device_id")
        _str(event, "new_device_id")
    elif event_type == "LOGIN":
        _validate_customer(_dict(event, "customer"))
        _str(event, "device_id")
        _str(event, "geo")
        _bool(event, "success")
    elif event_type == "MFS_CASHOUT":
        _validate_customer(_dict(event, "customer"))
        _str(event, "account_id")
        _int(event, "amount", 1)
        _str(event, "agent_id")
        _str(event, "geo")
        _optional_memo(event)
    elif event_type == "PASSWORD_RESET":
        _validate_customer(_dict(event, "customer"))
        _str(event, "device_id")
        _str(event, "method")
    elif event_type == "REMITTANCE_IN":
        _validate_customer(_dict(event, "customer"))
        _str(event, "account_id")
        _int(event, "amount", 1)
        _str(event, "source_country")
    elif event_type == "RULES_UPDATE":
        _validate_ruleset(_dict(event, "rules"))
    elif event_type == "SALARY_CREDIT":
        _validate_customer(_dict(event, "customer"))
        _str(event, "account_id")
        _int(event, "amount", 1)
        _str(event, "source")
    elif event_type == "SESSION_END":
        return
    elif event_type == "SESSION_START":
        _validate_config(_dict(event, "config"))
    elif event_type == "SIM_SWAP":
        _validate_customer(_dict(event, "customer"))
    elif event_type == "TRANSFER":
        _validate_customer(_dict(event, "customer"))
        _str(event, "account_id")
        _int(event, "amount", 1)
        rail = _str(event, "rail")
        if rail not in RAILS:
            _invalid()
        _str(event, "device_id")
        _str(event, "geo")
        _validate_counterparty(_dict(event, "counterparty"))
        _optional_memo(event)
    else:  # pragma: no cover - guarded by EVENT_TYPES
        raise ValidationError("UNKNOWN_TYPE")


def validate_event(data: Any) -> dict:
    """Validate a parsed JSON object and return it.

    Raises ValidationError with the exact status/code from the statement.
    """
    if not isinstance(data, dict):
        raise ValidationError("MALFORMED_JSON")

    # Envelope (received_at is optional and never used).
    _str(data, "session_id")
    _int(data, "seq", 1)
    event_type = _str(data, "type")
    ts = _str(data, "ts")
    if not is_timestamp(ts):
        _invalid()
    if "received_at" in data and data["received_at"] is not None:
        if not is_timestamp(data["received_at"]):
            _invalid()

    if event_type not in EVENT_TYPES:
        raise ValidationError("UNKNOWN_TYPE")

    _validate_type_fields(data, event_type)
    return data
