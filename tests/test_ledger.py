import asyncio

from app.main import SESSIONS
from tests.helpers import (
    analyst_verdict,
    bill_pay,
    card_txn,
    customer,
    login,
    make_rules,
    mfs_cashout,
    remittance,
    rule,
    salary,
    start_event,
    transfer,
)

HOLD_RULE = rule(
    "R-HOLD",
    10,
    "If the amount is 1000 or more, hold it for the analysts as an account takeover, and keep checking the rest.",
)
FREEZE_RULE = rule(
    "R-FREEZE",
    10,
    "If the amount is 1000 or more, decline it as an account takeover, and freeze the account, and don't check any further rules.",
)


async def post(client, event):
    return await client.post("/decide", json=event)


async def test_thirty_concurrent_withdrawals_never_overdraw(client):
    await post(client, start_event(balance=25000, gap_timeout_ms=1500))
    events = [
        transfer(seq=seq, ts=f"2026-12-10T23:{seq:02d}:00+06:00", amount=1000)
        for seq in range(2, 32)
    ]
    responses = await asyncio.gather(*(post(client, event) for event in events))
    assert all(response.status_code == 200 for response in responses)
    bodies = [response.json() for response in responses]
    approved = sum(1 for body in bodies if body["decision"] == "APPROVE")
    declined = sum(1 for body in bodies if body["decision"] == "DECLINE")
    assert approved == 25
    assert declined == 5
    assert all(body["balance_after"] >= 0 for body in bodies)
    session = SESSIONS["S-1"]
    assert session.accounts["A-1"].balance == 0
    # Responses are computed in seq order, so balance_after descends 24000..0.
    assert bodies[0]["balance_after"] == 24000
    assert bodies[24]["balance_after"] == 0
    assert bodies[25]["reason_codes"] == ["INSUFFICIENT_FUNDS"]


async def test_hold_reservation_fraud_release_and_legit_capture(client):
    await post(client, start_event(balance=10000, rules=make_rules([HOLD_RULE])))
    hold1 = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=3000))
    assert hold1.json()["decision"] == "HOLD"
    assert hold1.json()["balance_after"] == 7000
    assert SESSIONS["S-1"].accounts["A-1"].balance == 7000

    await post(client, analyst_verdict(seq=3, ref_seq=2, verdict="FRAUD"))
    assert SESSIONS["S-1"].accounts["A-1"].balance == 10000

    hold2 = await post(client, transfer(seq=4, ts="2026-12-10T22:50:00+06:00", amount=3000))
    assert hold2.json()["decision"] == "HOLD"
    assert hold2.json()["balance_after"] == 7000
    await post(client, analyst_verdict(seq=5, ts="2026-12-10T22:55:00+06:00", ref_seq=4, verdict="LEGIT"))
    assert SESSIONS["S-1"].accounts["A-1"].balance == 7000

    # A second verdict on the same hold has no further effect.
    await post(client, analyst_verdict(seq=6, ts="2026-12-10T22:56:00+06:00", ref_seq=4, verdict="FRAUD"))
    assert SESSIONS["S-1"].accounts["A-1"].balance == 7000


async def test_internal_transfer_approve_hold_legit_fraud(client):
    accounts = [
        {"account_id": "A-1", "customer_id": "C-1", "balance": 10000},
        {"account_id": "A-2", "customer_id": "C-2", "balance": 5000},
    ]
    await post(client, start_event(accounts=accounts, rules=make_rules([HOLD_RULE])))
    cp = {"account_id": "A-2", "bank": "Byte City", "name": "Receiver", "first_seen": None}

    # HOLD: sender reserved, receiver not credited yet.
    r2 = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=3000, rail="INTERNAL", counterparty=cp))
    assert r2.json()["decision"] == "HOLD"
    assert SESSIONS["S-1"].accounts["A-1"].balance == 7000
    assert SESSIONS["S-1"].accounts["A-2"].balance == 5000

    # LEGIT: capture and credit receiver.
    await post(client, analyst_verdict(seq=3, ref_seq=2, verdict="LEGIT"))
    assert SESSIONS["S-1"].accounts["A-1"].balance == 7000
    assert SESSIONS["S-1"].accounts["A-2"].balance == 8000

    # FRAUD on a held internal transfer: release sender, receiver unchanged.
    r4 = await post(client, transfer(seq=4, ts="2026-12-10T22:50:00+06:00", amount=2000, rail="INTERNAL", counterparty=cp))
    assert r4.json()["decision"] == "HOLD"
    assert SESSIONS["S-1"].accounts["A-1"].balance == 5000
    await post(client, analyst_verdict(seq=5, ts="2026-12-10T22:55:00+06:00", ref_seq=4, verdict="FRAUD"))
    assert SESSIONS["S-1"].accounts["A-1"].balance == 7000
    assert SESSIONS["S-1"].accounts["A-2"].balance == 8000


async def test_internal_transfer_approve_credits_receiver(client):
    accounts = [
        {"account_id": "A-1", "customer_id": "C-1", "balance": 10000},
        {"account_id": "A-2", "customer_id": "C-2", "balance": 5000},
    ]
    await post(client, start_event(accounts=accounts, rules=make_rules([])))
    cp = {"account_id": "A-2", "bank": "Byte City", "name": "Receiver", "first_seen": None}
    response = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=3000, rail="INTERNAL", counterparty=cp))
    assert response.json()["decision"] == "APPROVE"
    assert response.json()["balance_after"] == 7000
    assert SESSIONS["S-1"].accounts["A-2"].balance == 8000


async def test_hold_capacity_per_dhaka_hour(client):
    await post(client, start_event(balance=100000, hold_capacity=2, rules=make_rules([HOLD_RULE])))

    r2 = await post(client, transfer(seq=2, ts="2026-12-10T23:01:00+06:00", amount=1000))
    r3 = await post(client, transfer(seq=3, ts="2026-12-10T23:11:00+06:00", amount=1000))
    r4 = await post(client, transfer(seq=4, ts="2026-12-10T23:21:00+06:00", amount=1000))
    assert r2.json()["decision"] == "HOLD"
    assert r3.json()["decision"] == "HOLD"
    assert r4.json()["decision"] == "APPROVE"
    assert r4.json()["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert r4.json()["matched_rules"] == ["R-HOLD"]
    assert r4.json()["balance_after"] == 97000

    # Capacity never comes back when the hold is released.
    await post(client, analyst_verdict(seq=5, ts="2026-12-10T23:25:00+06:00", ref_seq=2, verdict="FRAUD"))
    r6 = await post(client, transfer(seq=6, ts="2026-12-10T23:31:00+06:00", amount=1000))
    assert r6.json()["decision"] == "APPROVE"
    assert r6.json()["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]

    # A new Dhaka hour has fresh capacity.
    r7 = await post(client, transfer(seq=7, ts="2026-12-11T00:01:00+06:00", amount=1000))
    assert r7.json()["decision"] == "HOLD"


async def test_freeze_blocks_money_out_but_not_money_in(client):
    await post(client, start_event(balance=100000, rules=make_rules([FREEZE_RULE])))
    r2 = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=5000))
    assert r2.json()["decision"] == "DECLINE"
    assert r2.json()["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert SESSIONS["S-1"].accounts["A-1"].frozen is True

    r3 = await post(client, transfer(seq=3, ts="2026-12-10T22:50:00+06:00", amount=100))
    assert r3.json()["decision"] == "DECLINE"
    assert r3.json()["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert r3.json()["matched_rules"] == []
    assert r3.json()["actions"] == []

    r4 = await post(client, salary(seq=4, ts="2026-12-10T23:00:00+06:00", amount=5000))
    assert r4.json()["decision"] == "APPROVE"
    assert r4.json()["balance_after"] == 105000
    assert SESSIONS["S-1"].accounts["A-1"].balance == 105000

    r5 = await post(client, transfer(seq=5, ts="2026-12-10T23:10:00+06:00", amount=100))
    assert r5.json()["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert r5.json()["balance_after"] == 105000


async def test_confirmed_fraud_after_fraud_verdict(client):
    fraud_rule = rule(
        "R-FRAUD-PAYEE",
        10,
        "If the payee has been confirmed as a fraudster, decline it as mule activity, and don't check any further rules.",
    )
    await post(client, start_event(balance=100000, rules=make_rules([fraud_rule])))
    cp = {"account_id": "X-9", "bank": "Other", "name": "Bad Payee", "first_seen": None}

    r2 = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000, counterparty=cp))
    assert r2.json()["decision"] == "APPROVE"
    assert r2.json()["facts"]["counterparty.confirmed_fraud"] is False

    await post(client, analyst_verdict(seq=3, ref_seq=2, verdict="FRAUD"))
    assert "X-9" in SESSIONS["S-1"].confirmed_fraud

    r4 = await post(client, transfer(seq=4, ts="2026-12-10T23:00:00+06:00", amount=1000, counterparty=cp))
    assert r4.json()["decision"] == "DECLINE"
    assert r4.json()["reason_codes"] == ["MULE_ACTIVITY"]
    assert r4.json()["facts"]["counterparty.confirmed_fraud"] is True


async def test_money_in_and_insufficient_funds(client):
    await post(client, start_event(balance=1000, rules=make_rules([])))
    r2 = await post(client, salary(seq=2, ts="2026-12-10T22:40:00+06:00", amount=5000))
    assert r2.json()["decision"] == "APPROVE"
    assert r2.json()["balance_after"] == 6000
    assert r2.json()["reason_codes"] == ["NONE"]
    assert r2.json()["matched_rules"] == []
    assert isinstance(r2.json()["explanation"], str)

    r3 = await post(client, remittance(seq=3, ts="2026-12-10T22:50:00+06:00", amount=2000))
    assert r3.json()["balance_after"] == 8000

    r4 = await post(client, transfer(seq=4, ts="2026-12-10T23:00:00+06:00", amount=9000))
    assert r4.json()["decision"] == "DECLINE"
    assert r4.json()["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert r4.json()["balance_after"] == 8000
    assert "facts" not in r4.json()


async def test_hold_and_verdict_for_other_money_out_types(client):
    await post(client, start_event(balance=10000, rules=make_rules([HOLD_RULE])))
    r2 = await post(client, mfs_cashout(seq=2, ts="2026-12-10T22:40:00+06:00", amount=2000))
    assert r2.json()["decision"] == "HOLD"
    assert r2.json()["balance_after"] == 8000
    await post(client, analyst_verdict(seq=3, ref_seq=2, verdict="FRAUD"))
    assert SESSIONS["S-1"].accounts["A-1"].balance == 10000

    r4 = await post(client, card_txn(seq=4, ts="2026-12-10T22:50:00+06:00", amount=2000))
    assert r4.json()["decision"] == "HOLD"
    await post(client, analyst_verdict(seq=5, ts="2026-12-10T22:55:00+06:00", ref_seq=4, verdict="LEGIT"))
    assert SESSIONS["S-1"].accounts["A-1"].balance == 8000

    r6 = await post(client, bill_pay(seq=6, ts="2026-12-10T23:00:00+06:00", amount=1000))
    assert r6.json()["decision"] == "HOLD"


async def test_verdict_on_non_hold_or_unprocessed_has_no_effect(client):
    await post(client, start_event(balance=10000, rules=make_rules([])))
    r2 = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000))
    assert r2.json()["decision"] == "APPROVE"
    await post(client, analyst_verdict(seq=3, ref_seq=2, verdict="FRAUD"))
    assert SESSIONS["S-1"].accounts["A-1"].balance == 9000

    # Future ref_seq: no effect.
    await post(client, analyst_verdict(seq=4, ts="2026-12-10T22:50:00+06:00", ref_seq=99, verdict="LEGIT"))
    assert SESSIONS["S-1"].accounts["A-1"].balance == 9000
