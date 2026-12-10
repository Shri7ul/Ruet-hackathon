"""Edge cases: ordering, idempotency, windows, holds, freezes and verdicts."""

from app.main import SESSIONS
from tests.helpers import (
    analyst_verdict,
    customer,
    login,
    make_rules,
    rule,
    salary,
    start_event,
    transfer,
)


async def post(client, event):
    return await client.post("/decide", json=event)


async def test_duplicate_after_rules_change_returns_stored_response(client):
    rules = make_rules([
        rule("R1", 10, "If the amount is at least 1000, hold it as mule activity, and keep checking the rest.")
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    first = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000))
    assert first.json()["decision"] == "HOLD"

    new_rules = make_rules([
        rule("R2", 10, "If the amount is at least 1000, decline it as mule activity, and keep checking the rest.")
    ])
    update = {
        "session_id": "S-1",
        "seq": 3,
        "type": "RULES_UPDATE",
        "ts": "2026-12-10T22:41:00+06:00",
        "received_at": "2026-12-10T22:41:00+06:00",
        "rules": new_rules,
    }
    assert (await post(client, update)).status_code == 200

    duplicate = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000))
    assert duplicate.status_code == 200
    assert duplicate.json() == first.json()


async def test_duplicate_ignores_received_at_only(client):
    """A duplicate is same session_id + seq + payload; received_at may differ."""
    assert (await post(client, start_event())).status_code == 200
    first = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000))
    assert first.status_code == 200

    duplicate_event = transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000)
    duplicate_event["received_at"] = "2026-12-10T23:59:59+06:00"
    duplicate = await post(client, duplicate_event)
    assert duplicate.status_code == 200
    assert duplicate.json() == first.json()


async def test_same_seq_different_payload_is_payload_mismatch(client):
    assert (await post(client, start_event())).status_code == 200
    assert (await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000))).status_code == 200

    changed = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=2000))
    assert changed.status_code == 409
    assert changed.json() == {"error": "PAYLOAD_MISMATCH"}


async def test_dropped_seq_given_up_and_late_copy_is_stale(client):
    assert (await post(client, start_event(gap_timeout_ms=100))).status_code == 200
    # seq 2 never arrives; seq 3 waits for the gap timer, then is processed.
    late_target = await post(client, transfer(seq=3, ts="2026-12-10T22:42:00+06:00", amount=1000))
    assert late_target.status_code == 200
    assert late_target.json()["decision"] == "APPROVE"

    late = await post(client, transfer(seq=2, ts="2026-12-10T22:41:00+06:00", amount=1000))
    assert late.status_code == 409
    assert late.json() == {"error": "STALE_SEQ"}

    # The late copy had no effect on the ledger.
    assert SESSIONS["S-1"].accounts["A-1"].balance == 99000


async def test_invalid_event_then_valid_event_same_seq(client):
    assert (await post(client, start_event())).status_code == 200
    invalid = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=0))
    assert invalid.status_code == 400

    valid = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000))
    assert valid.status_code == 200
    assert valid.json()["decision"] == "APPROVE"
    assert valid.json()["balance_after"] == 99000


async def test_window_includes_exactly_w_minutes(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            "If the number of outgoing payments from the same account in the 10 minutes before this one is 1 or more, "
            "hold it as mule activity, and keep checking the rest.",
        )
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    assert (await post(client, transfer(seq=2, ts="2026-12-10T22:30:00+06:00", amount=1000))).status_code == 200

    boundary = await post(client, transfer(seq=3, ts="2026-12-10T22:40:00+06:00", amount=1000))
    assert boundary.json()["decision"] == "HOLD"
    assert boundary.json()["facts"] == {"f.out_count_10m": 1}


async def test_window_excludes_w_minutes_plus_one_second(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            "If the number of outgoing payments from the same account in the 10 minutes before this one is 1 or more, "
            "hold it as mule activity, and keep checking the rest.",
        )
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    assert (await post(client, transfer(seq=2, ts="2026-12-10T22:29:59+06:00", amount=1000))).status_code == 200

    outside = await post(client, transfer(seq=3, ts="2026-12-10T22:40:00+06:00", amount=1000))
    assert outside.json()["decision"] == "APPROVE"
    assert outside.json()["facts"] == {"f.out_count_10m": 0}


async def test_missing_fact_neq_and_not_in_are_false(client):
    rules = make_rules([
        rule("R1", 10, 'If the memo is not equal to "X", decline it as mule activity, and keep checking the rest.'),
        rule("R2", 20, 'If the memo is none of these: "X", hold it as mule activity, and keep checking the rest.'),
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    response = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000))
    body = response.json()
    assert body["decision"] == "APPROVE"
    assert body["matched_rules"] == []
    assert body["facts"] == {}


async def test_not_over_missing_fact_is_true(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            'If it is not the case that the memo is not equal to "X", decline it as mule activity, and keep checking the rest.',
        )
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    response = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000))
    assert response.json()["decision"] == "DECLINE"
    assert response.json()["matched_rules"] == ["R1"]


async def test_boolean_and_number_strictness(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            "If the transaction was made from home, hold it as mule activity, and keep checking the rest.",
        ),
        rule("R2", 20, "If the amount is not equal to the number 1, decline it as card testing, and keep checking the rest."),
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200

    both = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000))
    assert both.json()["decision"] == "DECLINE"
    assert both.json()["matched_rules"] == ["R1", "R2"]
    assert both.json()["facts"] == {"txn.geo_is_home": True}

    neither = await post(
        client, transfer(seq=3, ts="2026-12-10T22:41:00+06:00", amount=1, geo="Sylhet")
    )
    assert neither.json()["decision"] == "APPROVE"
    assert neither.json()["matched_rules"] == []

    # amount == 1 makes R2's neq false, so only the boolean fact matches.
    one = await post(client, transfer(seq=4, ts="2026-12-10T22:42:00+06:00", amount=1))
    assert one.json()["decision"] == "HOLD"
    assert one.json()["matched_rules"] == ["R1"]


async def test_freeze_blocks_money_out_but_not_money_in(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            "If the amount is at least 50000, decline it as an account takeover, freeze the account, and don't check any further rules.",
        )
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    frozen = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=60000))
    assert frozen.json()["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]

    blocked = await post(client, transfer(seq=3, ts="2026-12-10T22:41:00+06:00", amount=1000))
    assert blocked.json()["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert blocked.json()["balance_after"] == 100000

    credited = await post(client, salary(seq=4, ts="2026-12-10T22:42:00+06:00", amount=5000))
    assert credited.json()["decision"] == "APPROVE"
    assert credited.json()["balance_after"] == 105000


async def test_hold_capacity_per_dhaka_hour_and_no_consumption_on_approve(client):
    rules = make_rules([
        rule("R1", 10, "If the amount is at least 1, hold it as mule activity, and keep checking the rest.")
    ])
    assert (await post(client, start_event(rules=rules, hold_capacity=1))).status_code == 200

    first = await post(client, transfer(seq=2, ts="2026-12-10T22:10:00+06:00", amount=1000))
    assert first.json()["decision"] == "HOLD"

    second = await post(client, transfer(seq=3, ts="2026-12-10T22:11:00+06:00", amount=1000))
    assert second.json()["decision"] == "APPROVE"
    assert second.json()["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert second.json()["matched_rules"] == ["R1"]

    session = SESSIONS["S-1"]
    assert session.hold_usage[(2026, 12, 10, 22)] == 1  # the turned-APPROVE did not consume

    third = await post(client, transfer(seq=4, ts="2026-12-10T23:01:00+06:00", amount=1000))
    assert third.json()["decision"] == "HOLD"
    assert session.hold_usage[(2026, 12, 10, 23)] == 1


async def test_hold_then_fraud_releases_and_legit_captures_internal(client):
    rules = make_rules([
        rule("R1", 10, "If the amount is at least 1, hold it as mule activity, and keep checking the rest.")
    ])
    accounts = [
        {"account_id": "A-1", "customer_id": "C-1", "balance": 100000},
        {"account_id": "A-2", "customer_id": "C-2", "balance": 100000},
    ]
    assert (await post(client, start_event(rules=rules, accounts=accounts))).status_code == 200
    receiver = {"account_id": "A-2", "bank": "DBBL", "name": "Rina", "first_seen": "2026-01-01"}

    held = await post(
        client,
        transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000, rail="INTERNAL", counterparty=receiver),
    )
    assert held.json()["decision"] == "HOLD"
    assert (await post(client, analyst_verdict(seq=3, ts="2026-12-10T22:41:00+06:00", ref_seq=2, verdict="FRAUD"))).status_code == 200

    session = SESSIONS["S-1"]
    assert session.accounts["A-1"].balance == 100000
    assert session.accounts["A-2"].balance == 100000

    held2 = await post(
        client,
        transfer(seq=4, ts="2026-12-10T22:42:00+06:00", amount=1000, rail="INTERNAL", counterparty=receiver),
    )
    assert held2.json()["decision"] == "HOLD"
    assert (await post(client, analyst_verdict(seq=5, ts="2026-12-10T22:43:00+06:00", ref_seq=4, verdict="LEGIT"))).status_code == 200
    assert session.accounts["A-1"].balance == 99000
    assert session.accounts["A-2"].balance == 101000

    held3 = await post(client, transfer(seq=6, ts="2026-12-10T22:44:00+06:00", amount=1000))
    assert held3.json()["decision"] == "HOLD"
    assert (await post(client, analyst_verdict(seq=7, ts="2026-12-10T22:45:00+06:00", ref_seq=6, verdict="LEGIT"))).status_code == 200
    assert session.accounts["A-1"].balance == 98000  # captured, no receiver credit for NPSB


async def test_fraud_verdict_marks_payee_without_a_hold(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            "If the payee has been confirmed as a fraudster, decline it as mule activity, and keep checking the rest.",
        )
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    payee = {"account_id": "CP-9", "bank": "DBBL", "name": "Karim", "first_seen": "2026-01-01"}

    first = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000, counterparty=payee))
    assert first.json()["decision"] == "APPROVE"

    assert (await post(client, analyst_verdict(seq=3, ts="2026-12-10T22:41:00+06:00", ref_seq=2, verdict="FRAUD"))).status_code == 200
    assert "CP-9" in SESSIONS["S-1"].confirmed_fraud

    second = await post(client, transfer(seq=4, ts="2026-12-10T22:42:00+06:00", amount=1000, counterparty=payee))
    assert second.json()["decision"] == "DECLINE"
    assert second.json()["matched_rules"] == ["R1"]


async def test_verdict_on_future_unprocessed_or_non_money_seq_has_no_effect(client):
    assert (await post(client, start_event())).status_code == 200
    assert (await post(client, login(seq=2, ts="2026-12-10T22:40:00+06:00", success=True))).status_code == 200
    invalid = await post(client, transfer(seq=3, ts="2026-12-10T22:41:00+06:00", amount=0))
    assert invalid.status_code == 400

    assert (await post(client, analyst_verdict(seq=4, ts="2026-12-10T22:42:00+06:00", ref_seq=99, verdict="FRAUD"))).status_code == 200
    assert (await post(client, analyst_verdict(seq=5, ts="2026-12-10T22:43:00+06:00", ref_seq=2, verdict="FRAUD"))).status_code == 200
    assert (await post(client, analyst_verdict(seq=6, ts="2026-12-10T22:44:00+06:00", ref_seq=3, verdict="FRAUD"))).status_code == 200

    session = SESSIONS["S-1"]
    assert session.confirmed_fraud == set()
    assert session.accounts["A-1"].balance == 100000
    assert session.holds == {}
