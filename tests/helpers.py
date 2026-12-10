from __future__ import annotations

from typing import Any


def customer(
    cid: str = "C-1",
    segment: str = "SALARIED",
    age_band: str = "26-35",
    account_age_days: int = 1000,
    last_active_days: int = 1,
    avg_monthly_out: int = 30000,
    home_geo: str = "Dhaka",
) -> dict:
    return {
        "id": cid,
        "segment": segment,
        "age_band": age_band,
        "account_age_days": account_age_days,
        "last_active_days": last_active_days,
        "avg_monthly_out": avg_monthly_out,
        "home_geo": home_geo,
    }


def make_rules(items: list[dict], default: dict | None = None, version: str = "R-1") -> dict:
    return {
        "version": version,
        "default": default or {"decision": "APPROVE", "reason": "NONE"},
        "rules": items,
    }


def rule(rule_id: str, priority: int, text: str, enabled: bool = True) -> dict:
    return {"id": rule_id, "priority": priority, "enabled": enabled, "text": text}


def start_event(
    session_id: str = "S-1",
    seq: int = 1,
    ts: str = "2026-12-10T22:30:00+06:00",
    balance: int = 100000,
    accounts: list[dict] | None = None,
    rules: dict | None = None,
    hold_capacity: int = 5,
    gap_timeout_ms: int = 1500,
) -> dict:
    if accounts is None:
        accounts = [{"account_id": "A-1", "customer_id": "C-1", "balance": balance}]
    if rules is None:
        rules = make_rules([])
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "SESSION_START",
        "ts": ts,
        "received_at": ts,
        "config": {
            "night_start": "2026-12-10T22:30:00+06:00",
            "night_end": "2026-12-11T04:00:00+06:00",
            "hold_capacity_per_hour": hold_capacity,
            "gap_timeout_ms": gap_timeout_ms,
            "accounts": accounts,
            "rules": rules,
        },
    }


def transfer(
    session_id: str = "S-1",
    seq: int = 2,
    ts: str = "2026-12-10T22:40:00+06:00",
    amount: int = 1000,
    account_id: str = "A-1",
    customer_block: dict | None = None,
    rail: str = "NPSB",
    device_id: str = "D-1",
    geo: str = "Dhaka",
    counterparty: dict | None = None,
    memo: Any = None,
) -> dict:
    event = {
        "session_id": session_id,
        "seq": seq,
        "type": "TRANSFER",
        "ts": ts,
        "received_at": ts,
        "customer": customer_block or customer(),
        "account_id": account_id,
        "amount": amount,
        "rail": rail,
        "device_id": device_id,
        "geo": geo,
        "counterparty": counterparty
        or {"account_id": "X-1", "bank": "Other", "name": "Payee", "first_seen": None},
    }
    if memo is not None:
        event["memo"] = memo
    return event


def login(
    session_id: str = "S-1",
    seq: int = 2,
    ts: str = "2026-12-10T22:40:00+06:00",
    success: bool = True,
    customer_block: dict | None = None,
    device_id: str = "D-1",
    geo: str = "Dhaka",
) -> dict:
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "LOGIN",
        "ts": ts,
        "received_at": ts,
        "customer": customer_block or customer(),
        "device_id": device_id,
        "geo": geo,
        "success": success,
    }


def salary(
    session_id: str = "S-1",
    seq: int = 2,
    ts: str = "2026-12-10T22:40:00+06:00",
    amount: int = 5000,
    account_id: str = "A-1",
    customer_block: dict | None = None,
) -> dict:
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "SALARY_CREDIT",
        "ts": ts,
        "received_at": ts,
        "customer": customer_block or customer(),
        "account_id": account_id,
        "amount": amount,
        "source": "Employer",
    }


def analyst_verdict(
    session_id: str = "S-1",
    seq: int = 3,
    ts: str = "2026-12-10T22:45:00+06:00",
    ref_seq: int = 2,
    verdict: str = "FRAUD",
) -> dict:
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "ANALYST_VERDICT",
        "ts": ts,
        "received_at": ts,
        "ref_seq": ref_seq,
        "verdict": verdict,
    }


def mfs_cashout(
    session_id: str = "S-1",
    seq: int = 2,
    ts: str = "2026-12-10T22:40:00+06:00",
    amount: int = 1000,
    account_id: str = "A-1",
    customer_block: dict | None = None,
    agent_id: str = "AG-1",
    geo: str = "Dhaka",
    memo: Any = None,
) -> dict:
    event = {
        "session_id": session_id,
        "seq": seq,
        "type": "MFS_CASHOUT",
        "ts": ts,
        "received_at": ts,
        "customer": customer_block or customer(),
        "account_id": account_id,
        "amount": amount,
        "agent_id": agent_id,
        "geo": geo,
    }
    if memo is not None:
        event["memo"] = memo
    return event


def card_txn(
    session_id: str = "S-1",
    seq: int = 2,
    ts: str = "2026-12-10T22:40:00+06:00",
    amount: int = 1000,
    account_id: str = "A-1",
    customer_block: dict | None = None,
    card_id: str = "CARD-1",
    entry_mode: str = "ONLINE",
    merchant: dict | None = None,
) -> dict:
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "CARD_TXN",
        "ts": ts,
        "received_at": ts,
        "customer": customer_block or customer(),
        "account_id": account_id,
        "amount": amount,
        "card_id": card_id,
        "merchant": merchant or {"id": "M-1", "category": "GROCERY", "country": "BD"},
        "entry_mode": entry_mode,
    }


def bill_pay(
    session_id: str = "S-1",
    seq: int = 2,
    ts: str = "2026-12-10T22:40:00+06:00",
    amount: int = 1000,
    account_id: str = "A-1",
    customer_block: dict | None = None,
    biller_category: str = "ELECTRICITY",
) -> dict:
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "BILL_PAY",
        "ts": ts,
        "received_at": ts,
        "customer": customer_block or customer(),
        "account_id": account_id,
        "amount": amount,
        "biller_category": biller_category,
    }


def remittance(
    session_id: str = "S-1",
    seq: int = 2,
    ts: str = "2026-12-10T22:40:00+06:00",
    amount: int = 5000,
    account_id: str = "A-1",
    customer_block: dict | None = None,
) -> dict:
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "REMITTANCE_IN",
        "ts": ts,
        "received_at": ts,
        "customer": customer_block or customer(),
        "account_id": account_id,
        "amount": amount,
        "source_country": "UAE",
    }
