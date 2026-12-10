"""All section-6 features and section-5 built-in facts.

Feature computation is lazy: the engine asks only for the names the live
ruleset reads. History is every valid, non-duplicate processed event of the
night, in seq order, whatever decision it received.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable, NamedTuple

from .common import (
    MISSING,
    get_path,
    in_window,
    is_number,
    minutes_since,
    same_value,
    type_tag,
)

OUT_TYPES = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})


class HistoryEvent(NamedTuple):
    event: dict
    ts: datetime


def _amount_ge_10000(event: dict) -> bool:
    amount = event.get("amount")
    return is_number(amount) and amount >= 10000


def _amount_le_100(event: dict) -> bool:
    amount = event.get("amount")
    return is_number(amount) and amount <= 100


def _new_payee(event: dict) -> bool:
    if event.get("type") != "TRANSFER":
        return False
    cp = event.get("counterparty")
    if not isinstance(cp, dict):
        return False
    return cp.get("first_seen") is None


def _login_failed(event: dict) -> bool:
    return event.get("type") == "LOGIN" and event.get("success") is False


def _login_ok(event: dict) -> bool:
    return event.get("type") == "LOGIN" and event.get("success") is True


FILTERS: dict[str, Callable[[dict], bool]] = {
    "big_amount": _amount_ge_10000,
    "small_amount": _amount_le_100,
    "new_payee": _new_payee,
    "login_fail": _login_failed,
    "login_ok": _login_ok,
}


@dataclass(frozen=True)
class WindowSpec:
    types: frozenset[str]
    key: str
    window: int
    cur: bool
    measure: str  # count | sum | max | distinct
    value_path: str | None = None
    empty: Any = 0
    filter_name: str | None = None


@dataclass(frozen=True)
class LatestSpec:
    types: frozenset[str]
    key: str
    minutes: bool
    value_path: str | None = None
    filter_name: str | None = None


def _fs(*types: str) -> frozenset[str]:
    return frozenset(types)


WINDOW_SPECS: dict[str, WindowSpec] = {}


def _w(
    name: str,
    types: frozenset[str],
    key: str,
    window: int,
    cur: bool,
    measure: str,
    value_path: str | None = None,
    empty: Any = 0,
    filter_name: str | None = None,
) -> None:
    WINDOW_SPECS[name] = WindowSpec(types, key, window, cur, measure, value_path, empty, filter_name)


# Distinct / count / sum / max features.
_w("f.agents_90m", _fs("MFS_CASHOUT"), "account_id", 90, True, "distinct", "agent_id", 0)
_w("f.bills_20m", _fs("BILL_PAY"), "account_id", 20, False, "count", None, 0)
for name, window in (
    ("f.card_30m", 30),
    ("f.card_txn_15m", 15),
    ("f.card_count_10m", 10),
    ("f.card_cnt_5m", 5),
):
    _w(name, _fs("CARD_TXN"), "card_id", window, False, "count", None, 0)
_w("f.card_max_120m", _fs("CARD_TXN"), "card_id", 120, True, "max", "amount", MISSING)
_w("f.card_max_30m", _fs("CARD_TXN"), "card_id", 30, False, "max", "amount", MISSING)
_w("f.cash_count_60m", _fs("MFS_CASHOUT"), "customer.id", 60, False, "count", None, 0)
_w("f.cash_max_45m", _fs("MFS_CASHOUT"), "account_id", 45, False, "max", "amount", MISSING)
_w("f.cashouts_10m", _fs("MFS_CASHOUT"), "account_id", 10, False, "count", None, 0)
_w("f.cp_senders_30m", _fs("TRANSFER"), "counterparty.account_id", 30, True, "distinct", "account_id", 0)
_w("f.senders_15m", _fs("TRANSFER"), "counterparty.account_id", 15, True, "distinct", "account_id", 0)
_w("f.senders_to_cp_60m", _fs("TRANSFER"), "counterparty.account_id", 60, True, "distinct", "account_id", 0)
_w("f.payers_60m", _fs("TRANSFER"), "counterparty.account_id", 60, False, "distinct", "account_id", 0)
_w("f.cust_amt_60m", _fs("TRANSFER", "LOGIN"), "customer.id", 60, False, "sum", "amount", 0)
_w("f.dev_big_60m", _fs("TRANSFER", "MFS_CASHOUT"), "device_id", 60, False, "count", None, 0, "big_amount")
_w("f.dev_fail_30m", _fs("LOGIN"), "device_id", 30, False, "count", None, 0, "login_fail")
_w("f.dev_people_60m", _fs("LOGIN", "TRANSFER"), "device_id", 60, False, "distinct", "customer.id", 0)
_w("f.devices_60m", _fs("LOGIN"), "customer.id", 60, False, "distinct", "device_id", 0)
_w("f.failed_25m", _fs("LOGIN"), "customer.id", 25, False, "count", None, 0, "login_fail")
for window in (20, 30, 45, 60):
    _w(f"f.failed_logins_{window}m", _fs("LOGIN"), "customer.id", window, False, "count", None, 0, "login_fail")
for window in (10, 15, 20, 25, 30):
    _w(f"f.out_count_{window}m", OUT_TYPES, "account_id", window, False, "count", None, 0)
_w("f.out_cnt_60m", OUT_TYPES, "account_id", 60, False, "count", None, 0)
for window in (15, 30, 60, 90):
    _w(f"f.out_sum_{window}m", OUT_TYPES, "account_id", window, False, "sum", "amount", 0)
_w("f.out_sum_30m_inc", OUT_TYPES, "account_id", 30, True, "sum", "amount", 0)
_w("f.out_new_sum_90m", _fs("TRANSFER"), "account_id", 90, False, "sum", "amount", 0, "new_payee")
_w("f.small_card_10m", _fs("CARD_TXN"), "card_id", 10, False, "count", None, 0, "small_amount")
_w("f.tr_max_60m", _fs("TRANSFER"), "account_id", 60, False, "max", "amount", MISSING)


LATEST_SPECS: dict[str, LatestSpec] = {
    "f.last_memo": LatestSpec(_fs("TRANSFER"), "account_id", False, "memo"),
    "f.last_out_memo": LatestSpec(_fs("TRANSFER", "MFS_CASHOUT"), "account_id", False, "memo"),
    "f.last_reset_method": LatestSpec(_fs("PASSWORD_RESET"), "customer.id", False, "method"),
    "f.new_device": LatestSpec(_fs("DEVICE_CHANGE"), "customer.id", False, "new_device_id"),
    "f.mins_since_device_change": LatestSpec(_fs("DEVICE_CHANGE"), "customer.id", True),
    "f.mins_since_sim_swap": LatestSpec(_fs("SIM_SWAP"), "customer.id", True),
    "f.mins_since_reset": LatestSpec(_fs("PASSWORD_RESET"), "customer.id", True),
    "f.mins_since_fail": LatestSpec(_fs("LOGIN"), "customer.id", True, None, "login_fail"),
    "f.mins_since_login": LatestSpec(_fs("LOGIN"), "customer.id", True, None, "login_ok"),
    "f.mins_since_out": LatestSpec(OUT_TYPES, "account_id", True),
}


def _passes(filter_name: str | None, event: dict) -> bool:
    if filter_name is None:
        return True
    return FILTERS[filter_name](event)


def _window_feature(spec: WindowSpec, event: dict, ts: datetime, history: list[HistoryEvent]) -> Any:
    current_key = get_path(event, spec.key)
    if current_key is MISSING:
        return MISSING

    values: list[Any] = []
    for item in history:
        past = item.event
        if past.get("type") not in spec.types:
            continue
        if not _passes(spec.filter_name, past):
            continue
        key = get_path(past, spec.key)
        if key is MISSING or not same_value(key, current_key):
            continue
        if not in_window(item.ts, ts, spec.window):
            continue
        if spec.measure == "count":
            values.append(1)
        else:
            value = get_path(past, spec.value_path)  # type: ignore[arg-type]
            if value is MISSING:
                continue
            values.append(value)

    if spec.cur and event.get("type") in spec.types and _passes(spec.filter_name, event):
        if spec.measure == "count":
            values.append(1)
        else:
            value = get_path(event, spec.value_path)  # type: ignore[arg-type]
            if value is not MISSING:
                values.append(value)

    if not values:
        return spec.empty
    if spec.measure == "count":
        return len(values)
    if spec.measure == "sum":
        return sum(v for v in values if is_number(v))
    if spec.measure == "max":
        numeric = [v for v in values if is_number(v)]
        return max(numeric) if numeric else MISSING
    if spec.measure == "distinct":
        return len({(type_tag(v), v) for v in values})
    return MISSING  # pragma: no cover


def _latest_feature(spec: LatestSpec, event: dict, ts: datetime, history: list[HistoryEvent]) -> Any:
    current_key = get_path(event, spec.key)
    if current_key is MISSING:
        return MISSING

    best: HistoryEvent | None = None
    for item in history:
        past = item.event
        if past.get("type") not in spec.types:
            continue
        if not _passes(spec.filter_name, past):
            continue
        key = get_path(past, spec.key)
        if key is MISSING or not same_value(key, current_key):
            continue
        if best is None or item.ts >= best.ts:
            best = item
    if best is None:
        return MISSING
    if spec.minutes:
        return minutes_since(best.ts, ts)
    return get_path(best.event, spec.value_path)  # type: ignore[arg-type]


def _builtin(name: str, event: dict, ts: datetime, session: Any, balance_before: int) -> Any:
    if name == "account.balance":
        return balance_before
    if name == "txn.hour":
        return ts.hour
    if name == "txn.geo_is_home":
        geo = get_path(event, "geo")
        home = get_path(event, "customer.home_geo")
        if geo is MISSING or home is MISSING:
            return MISSING
        return geo == home
    if name == "txn.amount_pct_of_monthly_avg":
        amount = get_path(event, "amount")
        avg = get_path(event, "customer.avg_monthly_out")
        if not is_number(amount) or not is_number(avg):
            return MISSING
        return (int(amount) * 100) // max(1, int(avg))
    if name == "counterparty.is_new":
        if event.get("type") != "TRANSFER":
            return MISSING
        cp = event.get("counterparty")
        if not isinstance(cp, dict):
            return MISSING
        return cp.get("first_seen") is None
    if name == "counterparty.first_seen_days":
        if event.get("type") != "TRANSFER":
            return MISSING
        cp = event.get("counterparty")
        if not isinstance(cp, dict):
            return MISSING
        first_seen = cp.get("first_seen")
        if first_seen is None:
            return MISSING
        try:
            first_date = date.fromisoformat(first_seen)
        except (TypeError, ValueError):
            return MISSING
        return (ts.date() - first_date).days
    if name == "counterparty.confirmed_fraud":
        if event.get("type") != "TRANSFER":
            return MISSING
        cp = event.get("counterparty")
        if not isinstance(cp, dict):
            return MISSING
        account_id = cp.get("account_id")
        if not isinstance(account_id, str):
            return False
        return account_id in session.confirmed_fraud
    if name == "counterparty.mins_since_beneficiary_add":
        if event.get("type") != "TRANSFER":
            return MISSING
        customer_id = get_path(event, "customer.id")
        cp_account = get_path(event, "counterparty.account_id")
        if customer_id is MISSING or cp_account is MISSING:
            return MISSING
        best: HistoryEvent | None = None
        for item in session.history:
            past = item.event
            if past.get("type") != "BENEFICIARY_ADD":
                continue
            if get_path(past, "customer.id") != customer_id:
                continue
            if get_path(past, "beneficiary.account_id") != cp_account:
                continue
            if best is None or item.ts >= best.ts:
                best = item
        if best is None:
            return MISSING
        return minutes_since(best.ts, ts)
    return MISSING


def compute_fact(name: str, event: dict, ts: datetime, session: Any, balance_before: int) -> Any:
    """Return the fact value, or MISSING."""
    if name.startswith("event."):
        return get_path(event, name[6:])
    if name in WINDOW_SPECS:
        return _window_feature(WINDOW_SPECS[name], event, ts, session.history)
    if name in LATEST_SPECS:
        return _latest_feature(LATEST_SPECS[name], event, ts, session.history)
    return _builtin(name, event, ts, session, balance_before)


def compute_facts(
    names: list[str], event: dict, ts: datetime, session: Any, balance_before: int
) -> dict[str, Any]:
    """Compute names in order; MISSING becomes None for the response."""
    result: dict[str, Any] = {}
    for name in names:
        value = compute_fact(name, event, ts, session, balance_before)
        result[name] = None if value is MISSING else value
    return result
