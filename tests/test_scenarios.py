"""Full mini-nights for each fraud family, with hand-calculated expectations."""

from tests.helpers import (
    analyst_verdict,
    bill_pay,
    card_txn,
    customer,
    login,
    make_rules,
    mfs_cashout,
    rule,
    salary,
    start_event,
    transfer,
)


async def post(client, event):
    return await client.post("/decide", json=event)


def sim_swap(seq, ts, customer_block=None):
    return {
        "session_id": "S-1",
        "seq": seq,
        "type": "SIM_SWAP",
        "ts": ts,
        "received_at": ts,
        "customer": customer_block or customer(),
    }


def rules_update(seq, ts, rules):
    return {
        "session_id": "S-1",
        "seq": seq,
        "type": "RULES_UPDATE",
        "ts": ts,
        "received_at": ts,
        "rules": rules,
    }


async def test_account_takeover_sim_swap_new_payee_large_amount(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never "
            "paid before, and the amount is at least 50000 Taka, decline it as an account takeover, freeze the account, "
            "and don't check any further rules.",
        )
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    assert (await post(client, sim_swap(2, "2026-12-10T22:35:00+06:00"))).status_code == 200

    held = await post(client, transfer(seq=3, ts="2026-12-10T22:40:00+06:00", amount=60000))
    body = held.json()
    assert body["decision"] == "DECLINE"
    assert body["reason_codes"] == ["ACCOUNT_TAKEOVER"]
    assert body["matched_rules"] == ["R1"]
    assert body["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert body["balance_after"] == 100000
    assert body["facts"] == {"f.mins_since_sim_swap": 5, "counterparty.is_new": True}

    # Frozen: a later transfer is declined without touching the ledger.
    frozen = await post(client, transfer(seq=4, ts="2026-12-10T22:41:00+06:00", amount=1000))
    assert frozen.json()["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert frozen.json()["balance_after"] == 100000


async def test_mule_activity_many_senders_then_confirmed_fraud(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            "If the number of different accounts that sent transfers to the same payee account in the 30 minutes "
            "before this event is 3 or more, hold it as mule activity, and keep checking the rest.",
        ),
        rule(
            "R2",
            20,
            "If the payee has been confirmed as a fraudster, decline it as mule activity, and don't check any further rules.",
        ),
    ])
    accounts = [
        {"account_id": "A-1", "customer_id": "C-1", "balance": 100000},
        {"account_id": "A-2", "customer_id": "C-2", "balance": 100000},
        {"account_id": "A-3", "customer_id": "C-3", "balance": 100000},
    ]
    assert (await post(client, start_event(rules=rules, accounts=accounts))).status_code == 200

    payee = {"account_id": "CP-9", "bank": "DBBL", "name": "Karim", "first_seen": "2026-01-01"}
    for seq, account, ts in [
        (2, "A-1", "2026-12-10T22:31:00+06:00"),
        (3, "A-2", "2026-12-10T22:32:00+06:00"),
    ]:
        response = await post(client, transfer(seq=seq, ts=ts, amount=1000, account_id=account, counterparty=payee))
        assert response.json()["decision"] == "APPROVE"

    held = await post(
        client, transfer(seq=4, ts="2026-12-10T22:33:00+06:00", amount=1000, account_id="A-3", counterparty=payee)
    )
    body = held.json()
    assert body["decision"] == "HOLD"
    assert body["matched_rules"] == ["R1"]
    assert body["facts"] == {"f.cp_senders_30m": 3, "counterparty.confirmed_fraud": False}
    assert body["balance_after"] == 99000  # A-3 had its own 100000 balance

    verdict = await post(client, analyst_verdict(seq=5, ts="2026-12-10T22:35:00+06:00", ref_seq=4, verdict="FRAUD"))
    assert verdict.status_code == 200

    declined = await post(
        client, transfer(seq=6, ts="2026-12-10T22:36:00+06:00", amount=1000, counterparty=payee)
    )
    body = declined.json()
    assert body["decision"] == "DECLINE"
    assert body["reason_codes"] == ["MULE_ACTIVITY"]
    assert body["matched_rules"] == ["R1", "R2"]
    assert body["facts"] == {"f.cp_senders_30m": 3, "counterparty.confirmed_fraud": True}
    assert body["balance_after"] == 99000  # A-3's hold was released on FRAUD


async def test_card_testing_small_payments_on_one_card(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            "If the number of card payments of the same card in the 5 minutes before this event is 4 or more, "
            "decline it as card testing, and keep checking the rest.",
        ),
        rule(
            "R2",
            20,
            "If the number of card payments of the same card in the 10 minutes before this event is 4 or more and "
            "the largest amount among the card payments of the same card in the 30 minutes before this event is "
            "500 or less, hold it as card testing, and keep checking the rest.",
        ),
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    for seq, minute in enumerate([31, 32, 33, 34], start=2):
        response = await post(
            client, card_txn(seq=seq, ts=f"2026-12-10T22:{minute}:00+06:00", amount=100)
        )
        assert response.json()["decision"] == "APPROVE"

    response = await post(client, card_txn(seq=6, ts="2026-12-10T22:35:00+06:00", amount=100))
    body = response.json()
    assert body["decision"] == "DECLINE"
    assert body["matched_rules"] == ["R1", "R2"]
    assert body["reason_codes"] == ["CARD_TESTING"]
    assert body["facts"] == {"f.card_cnt_5m": 4, "f.card_count_10m": 4, "f.card_max_30m": 100}
    assert body["balance_after"] == 99600


async def test_mfs_cashout_agents_count_and_max(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            "If the number of different agents used for the MFS cash-outs of the same account in the 90 minutes "
            "before this event is 3 or more, hold it as mule activity, and keep checking the rest.",
        ),
        rule(
            "R2",
            20,
            "If the number of MFS cash-outs of the same account in the 10 minutes before this event is 4 or more, "
            "decline it as mule activity, and keep checking the rest.",
        ),
        rule(
            "R3",
            30,
            "If the largest amount among the MFS cash-outs of the same account in the 45 minutes before this event "
            "is more than 20000, decline it as mule activity, and keep checking the rest.",
        ),
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    for seq, (agent, minute) in enumerate([("AG-1", 31), ("AG-2", 32)], start=2):
        response = await post(
            client,
            mfs_cashout(seq=seq, ts=f"2026-12-10T22:{minute}:00+06:00", amount=1000, agent_id=agent),
        )
        assert response.json()["decision"] == "APPROVE"

    third = await post(
        client, mfs_cashout(seq=4, ts="2026-12-10T22:33:00+06:00", amount=1000, agent_id="AG-3")
    )
    assert third.json()["decision"] == "HOLD"
    assert third.json()["balance_after"] == 97000

    held = await post(
        client, mfs_cashout(seq=5, ts="2026-12-10T22:34:00+06:00", amount=25000, agent_id="AG-4")
    )
    assert held.json()["decision"] == "HOLD"
    assert held.json()["balance_after"] == 72000

    response = await post(
        client, mfs_cashout(seq=6, ts="2026-12-10T22:35:00+06:00", amount=25000, agent_id="AG-4")
    )
    body = response.json()
    assert body["decision"] == "DECLINE"
    assert body["matched_rules"] == ["R1", "R2", "R3"]
    assert body["reason_codes"] == ["MULE_ACTIVITY"]
    assert body["facts"] == {"f.agents_90m": 4, "f.cashouts_10m": 4, "f.cash_max_45m": 25000}
    assert body["balance_after"] == 72000


async def test_social_engineering_memo_and_amount_ratio(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            'If the memo contains any of these, ignoring case: "ক্যাশ", "bonus", decline it as a social engineering '
            "scam, and keep checking the rest.",
        ),
        rule(
            "R2",
            20,
            "If the customer is aged 60 or more and the amount is at least 100 percent of their average monthly "
            "outgoing amount, hold it as a social engineering scam, and keep checking the rest.",
        ),
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    elderly = customer(age_band="60+", avg_monthly_out=30000)
    response = await post(
        client,
        transfer(
            seq=2,
            ts="2026-12-10T22:40:00+06:00",
            amount=30000,
            customer_block=elderly,
            memo="ক্যাশ Bonus",
        ),
    )
    body = response.json()
    assert body["decision"] == "DECLINE"
    assert body["matched_rules"] == ["R1", "R2"]
    assert body["reason_codes"] == ["SOCIAL_ENGINEERING_SCAM"]
    assert body["facts"] == {"txn.amount_pct_of_monthly_avg": 100}
    assert body["balance_after"] == 100000


async def test_dormant_reactivation_home_and_hour(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            "If the customer's last active days is more than 90, and the transaction was made from home, and the "
            "hour is at least 22, hold it as a dormant reactivation, and keep checking the rest.",
        )
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    dormant = customer(last_active_days=120, home_geo="Dhaka")
    response = await post(
        client,
        transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=5000, customer_block=dormant),
    )
    body = response.json()
    assert body["decision"] == "HOLD"
    assert body["matched_rules"] == ["R1"]
    assert body["facts"] == {"txn.geo_is_home": True, "txn.hour": 22}
    assert body["balance_after"] == 95000


async def test_rules_update_reads_history_before_it_existed(client):
    start_rules = make_rules([
        rule("R1", 10, "If the amount is at least 1000, approve it with no fraud reason, and keep checking the rest.")
    ])
    assert (await post(client, start_event(rules=start_rules))).status_code == 200
    for seq, minute in [(2, 31), (3, 32), (4, 33)]:
        response = await post(
            client, transfer(seq=seq, ts=f"2026-12-10T22:{minute}:00+06:00", amount=1000)
        )
        assert response.json()["decision"] == "APPROVE"

    new_rules = make_rules([
        rule(
            "R2",
            10,
            "If the number of outgoing payments from the same account in the 10 minutes before this one is 3 or "
            "more, hold it as mule activity, and keep checking the rest.",
        )
    ])
    assert (await post(client, rules_update(5, "2026-12-10T22:34:00+06:00", new_rules))).status_code == 200

    response = await post(client, transfer(seq=6, ts="2026-12-10T22:35:00+06:00", amount=1000))
    body = response.json()
    assert body["decision"] == "HOLD"
    assert body["matched_rules"] == ["R2"]
    assert body["facts"] == {"f.out_count_10m": 3}
    assert body["balance_after"] == 96000


async def test_disabled_rule_priority_and_stop(client):
    rules = make_rules([
        rule(
            "R1",
            10,
            "If the amount is at least 1, decline it as card testing, and don't check any further rules.",
            enabled=False,
        ),
        rule(
            "R2",
            20,
            "If the amount is at least 1000, hold it as mule activity, and don't check any further rules.",
        ),
        rule(
            "R3",
            20,
            "If the amount is at least 1000, decline it as card testing, and keep checking the rest.",
        ),
        rule(
            "R4",
            30,
            "If the amount is at least 1000, decline it as an account takeover, and keep checking the rest.",
        ),
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    response = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000))
    body = response.json()
    assert body["decision"] == "HOLD"
    assert body["matched_rules"] == ["R2"]
    assert body["facts"] == {}
    assert body["balance_after"] == 99000


async def test_priority_order_and_id_tie_break(client):
    rules = make_rules([
        rule("R-Z", 10, "If the amount is at least 1000, hold it as mule activity, and keep checking the rest."),
        rule("R-A", 20, "If the amount is at least 1000, hold it as mule activity, and keep checking the rest."),
        rule("R-B", 20, "If the amount is at least 1000, decline it as card testing, and keep checking the rest."),
    ])
    assert (await post(client, start_event(rules=rules))).status_code == 200
    response = await post(client, transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=1000))
    body = response.json()
    assert body["decision"] == "DECLINE"
    assert body["matched_rules"] == ["R-Z", "R-A", "R-B"]
    assert body["reason_codes"] == ["CARD_TESTING"]  # only the winning DECLINE rules
    assert body["balance_after"] == 100000


async def test_money_in_always_credits_even_after_freeze(client):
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

    credited = await post(client, salary(seq=3, ts="2026-12-10T22:41:00+06:00", amount=5000))
    body = credited.json()
    assert body["decision"] == "APPROVE"
    assert body["balance_after"] == 105000
    assert "facts" not in body
