import json

import pytest

from app.compiler import compile_ruleset, parse_rule_text, _validate_parts


def test_night0_r1_compiles_to_doc():
    text = (
        "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, "
        "and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing "
        "payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one, then decline it "
        "as an account takeover, freeze the account, and don't check any further rules."
    )
    expected = {
        "when": {
            "all": [
                {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                {"fact": "counterparty.is_new", "op": "eq", "value": True},
                {"any": [
                    {"fact": "event.amount", "op": "gte", "value": 50000},
                    {"fact": "f.out_count_10m", "op": "gte", "value": 1},
                ]},
            ]
        },
        "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
        "stop": True,
    }
    assert parse_rule_text(text) == expected


def test_night0_r2_compiles_to_doc():
    r2 = (
        "Decline it as an account takeover and freeze the account when three things come together: the customer's latest SIM "
        "swap was 60 minutes ago or less, it's a transfer to a payee this customer has never paid before, and either the amount "
        "is at least 50000 Taka or this account already made at least 1 outgoing payment (a transfer, MFS cash-out, card payment "
        "or bill payment) in the 10 minutes before this one. Once that matches, don't check any further rules."
    )
    r3 = (
        "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped "
        "60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest."
    )
    expected_2 = {
        "when": {
            "all": [
                {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                {"fact": "counterparty.is_new", "op": "eq", "value": True},
                {"any": [
                    {"fact": "event.amount", "op": "gte", "value": 50000},
                    {"fact": "f.out_count_10m", "op": "gte", "value": 1},
                ]},
            ]
        },
        "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
        "stop": True,
    }
    expected_3 = {
        "when": {
            "all": [
                {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
                {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
            ]
        },
        "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
        "stop": False,
    }
    assert parse_rule_text(r2) == expected_2
    assert parse_rule_text(r3) == expected_3


PARAPHRASES = [
    (
        "If the amount is 50000 or more, decline it as an account takeover, and don't check any further rules.",
        {"fact": "event.amount", "op": "gte", "value": 50000},
        "DECLINE", "ACCOUNT_TAKEOVER", False, True,
    ),
    (
        "If the amount is no more than 1000, approve it with no fraud reason, and keep checking the rest.",
        {"fact": "event.amount", "op": "lte", "value": 1000},
        "APPROVE", "NONE", False, False,
    ),
    (
        "If the amount is more than 5000, hold it for the analysts as mule activity, and keep checking the rest.",
        {"fact": "event.amount", "op": "gt", "value": 5000},
        "HOLD", "MULE_ACTIVITY", False, False,
    ),
    (
        "If the amount is less than 100, decline it as card testing, and keep checking the rest.",
        {"fact": "event.amount", "op": "lt", "value": 100},
        "DECLINE", "CARD_TESTING", False, False,
    ),
    (
        "If the rail is not equal to RTGS, decline it as mule activity, and keep checking the rest.",
        {"fact": "event.rail", "op": "neq", "value": "RTGS"},
        "DECLINE", "MULE_ACTIVITY", False, False,
    ),
    (
        "If the rail is one of RTGS or NPSB, hold it for the analysts as mule activity, and keep checking the rest.",
        {"fact": "event.rail", "op": "in", "value": ["RTGS", "NPSB"]},
        "HOLD", "MULE_ACTIVITY", False, False,
    ),
    (
        'If the rail is none of these: "BEFTN", hold it for the analysts as mule activity, and keep checking the rest.',
        {"fact": "event.rail", "op": "not_in", "value": ["BEFTN"]},
        "HOLD", "MULE_ACTIVITY", False, False,
    ),
    (
        'If the memo contains any of these, ignoring case: "cash", "বোনাস", approve it with no fraud reason, and keep checking the rest.',
        {"fact": "event.memo", "op": "contains_any", "value": ["cash", "বোনাস"]},
        "APPROVE", "NONE", False, False,
    ),
    (
        "If it is not the case that the amount is 50000 or more, decline it as an account takeover, and keep checking the rest.",
        {"not": {"fact": "event.amount", "op": "gte", "value": 50000}},
        "DECLINE", "ACCOUNT_TAKEOVER", False, False,
    ),
    (
        "If both the amount is at least 10000 and the rail is RTGS, decline it as an account takeover, and don't check any further rules.",
        {"all": [
            {"fact": "event.amount", "op": "gte", "value": 10000},
            {"fact": "event.rail", "op": "eq", "value": "RTGS"},
        ]},
        "DECLINE", "ACCOUNT_TAKEOVER", False, True,
    ),
    (
        "If either the amount is at least 10000 or the rail is RTGS, hold it as mule activity, and keep checking the rest.",
        {"any": [
            {"fact": "event.amount", "op": "gte", "value": 10000},
            {"fact": "event.rail", "op": "eq", "value": "RTGS"},
        ]},
        "HOLD", "MULE_ACTIVITY", False, False,
    ),
    (
        "If all of these: the amount is at least 10000, the rail is RTGS, and the customer is elderly, decline it as an account takeover, and keep checking the rest.",
        {"all": [
            {"fact": "event.amount", "op": "gte", "value": 10000},
            {"fact": "event.rail", "op": "eq", "value": "RTGS"},
            {"fact": "event.customer.segment", "op": "eq", "value": "ELDERLY"},
        ]},
        "DECLINE", "ACCOUNT_TAKEOVER", False, False,
    ),
    (
        "If any one of these: the amount is at least 10000, the rail is RTGS, hold it as mule activity, and keep checking the rest.",
        {"any": [
            {"fact": "event.amount", "op": "gte", "value": 10000},
            {"fact": "event.rail", "op": "eq", "value": "RTGS"},
        ]},
        "HOLD", "MULE_ACTIVITY", False, False,
    ),
    (
        "If the customer is aged 60 or more, hold it for the analysts as a social engineering scam, and keep checking the rest.",
        {"fact": "event.customer.age_band", "op": "eq", "value": "60+"},
        "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False,
    ),
    (
        "If the customer's segment is ELDERLY, decline it as a dormant reactivation, and keep checking the rest.",
        {"fact": "event.customer.segment", "op": "eq", "value": "ELDERLY"},
        "DECLINE", "DORMANT_REACTIVATION", False, False,
    ),
    (
        "If the card was used online, decline it as card testing, and keep checking the rest.",
        {"fact": "event.entry_mode", "op": "eq", "value": "ONLINE"},
        "DECLINE", "CARD_TESTING", False, False,
    ),
    (
        "If the login succeeded, approve it with no fraud reason, and keep checking the rest.",
        {"fact": "event.success", "op": "eq", "value": True},
        "APPROVE", "NONE", False, False,
    ),
    (
        "If the payee is new, hold it as mule activity, and keep checking the rest.",
        {"fact": "counterparty.is_new", "op": "eq", "value": True},
        "HOLD", "MULE_ACTIVITY", False, False,
    ),
    (
        "If the amount is one of 100, 200, decline it as card testing, and keep checking the rest.",
        {"fact": "event.amount", "op": "in", "value": [100, 200]},
        "DECLINE", "CARD_TESTING", False, False,
    ),
    (
        "If the amount is not equal to the number 1, decline it as card testing, and keep checking the rest.",
        {"fact": "event.amount", "op": "neq", "value": 1},
        "DECLINE", "CARD_TESTING", False, False,
    ),
    (
        'If the memo is "Cash", decline it as card testing, and keep checking the rest.',
        {"fact": "event.memo", "op": "eq", "value": "Cash"},
        "DECLINE", "CARD_TESTING", False, False,
    ),
    (
        "If the account balance is less than 1000, hold it as a dormant reactivation, and keep checking the rest.",
        {"fact": "account.balance", "op": "lt", "value": 1000},
        "HOLD", "DORMANT_REACTIVATION", False, False,
    ),
    (
        "If the transaction was made from home, decline it as an account takeover, and keep checking the rest.",
        {"fact": "txn.geo_is_home", "op": "eq", "value": True},
        "DECLINE", "ACCOUNT_TAKEOVER", False, False,
    ),
    (
        "If the hour is at least 22, hold it as mule activity, and keep checking the rest.",
        {"fact": "txn.hour", "op": "gte", "value": 22},
        "HOLD", "MULE_ACTIVITY", False, False,
    ),
    (
        "If the payee has been confirmed as a fraudster, decline it as mule activity, and don't check any further rules.",
        {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True},
        "DECLINE", "MULE_ACTIVITY", False, True,
    ),
]


@pytest.mark.parametrize("text,when,decision,reason,freeze,stop", PARAPHRASES)
def test_paraphrases(text, when, decision, reason, freeze, stop):
    compiled = parse_rule_text(text)
    assert compiled is not None, text
    assert compiled["when"] == when
    assert compiled["then"] == {"decision": decision, "reason": reason, "freeze": freeze}
    assert compiled["stop"] is stop


def test_unknown_fact_compiles_to_missing_leaf():
    compiled = parse_rule_text(
        "If the customer's risk score is 80 or more, decline it as mule activity, and keep checking the rest."
    )
    assert compiled is not None
    assert compiled["when"]["fact"].startswith("unknown.")
    assert compiled["when"]["op"] == "gte"
    assert compiled["when"]["value"] == 80


FEATURE_RULES = [
    (
        "If the number of different accounts that sent transfers to the same payee account in the 30 minutes before this event is 3 or more, decline it as mule activity, and keep checking the rest.",
        {"fact": "f.cp_senders_30m", "op": "gte", "value": 3},
    ),
    (
        "If the number of different senders to the same payee account in the 15 minutes before this event is at least 2, hold it as mule activity, and keep checking the rest.",
        {"fact": "f.senders_15m", "op": "gte", "value": 2},
    ),
    (
        "If the number of different accounts that paid the same payee account in the 60 minutes before this event is 4 or more, decline it as mule activity, and keep checking the rest.",
        {"fact": "f.payers_60m", "op": "gte", "value": 4},
    ),
    (
        "If the number of different accounts that sent transfers to the same payee account in the 60 minutes before this event, including this one, is 4 or more, decline it as mule activity, and keep checking the rest.",
        {"fact": "f.senders_to_cp_60m", "op": "gte", "value": 4},
    ),
    (
        "If the sum of amounts sent to a payee with first_seen missing or null in the 90 minutes before this event is at least 50000 Taka, hold it as mule activity, and keep checking the rest.",
        {"fact": "f.out_new_sum_90m", "op": "gte", "value": 50000},
    ),
    (
        'If the new_device_id of the latest earlier device change is "D-9", decline it as an account takeover, and keep checking the rest.',
        {"fact": "f.new_device", "op": "eq", "value": "D-9"},
    ),
    (
        "If the minutes since the latest earlier outgoing payment of the same account is 10 or less, hold it as an account takeover, and keep checking the rest.",
        {"fact": "f.mins_since_out", "op": "lte", "value": 10},
    ),
    (
        "If the number of different agents used for the MFS cash-outs of the same account in the 90 minutes before this event is 2 or more, decline it as mule activity, and keep checking the rest.",
        {"fact": "f.agents_90m", "op": "gte", "value": 2},
    ),
    (
        "If the largest amount among the MFS cash-outs of the same account in the 45 minutes before this event is more than 20000, hold it as mule activity, and keep checking the rest.",
        {"fact": "f.cash_max_45m", "op": "gt", "value": 20000},
    ),
    (
        "If the sum of amounts over the transfers or logins of the same customer in the 60 minutes before this event is at least 100000 Taka, decline it as an account takeover, and keep checking the rest.",
        {"fact": "f.cust_amt_60m", "op": "gte", "value": 100000},
    ),
    (
        "If the number of different customers among the logins or transfers of the same device in the 60 minutes before this event is 3 or more, decline it as mule activity, and keep checking the rest.",
        {"fact": "f.dev_people_60m", "op": "gte", "value": 3},
    ),
    (
        "If the number of different devices used in logins of the same customer in the 60 minutes before this event is 2 or more, hold it as an account takeover, and keep checking the rest.",
        {"fact": "f.devices_60m", "op": "gte", "value": 2},
    ),
    (
        "If the largest amount among the transfers from the same account in the 60 minutes before this event is more than 50000, decline it as mule activity, and keep checking the rest.",
        {"fact": "f.tr_max_60m", "op": "gt", "value": 50000},
    ),
    (
        "If the memo of the latest earlier transfer of the same account is \"Rent\", decline it as mule activity, and keep checking the rest.",
        {"fact": "f.last_memo", "op": "eq", "value": "Rent"},
    ),
    (
        "If the memo of the latest earlier transfer or MFS cash-out of the same account contains any of these, ignoring case: \"loan\", \"ঋণ\", hold it as mule activity, and keep checking the rest.",
        {"fact": "f.last_out_memo", "op": "contains_any", "value": ["loan", "ঋণ"]},
    ),
]


@pytest.mark.parametrize("text,leaf", FEATURE_RULES)
def test_feature_phrases_compile(text, leaf):
    compiled = parse_rule_text(text)
    assert compiled is not None, text
    assert compiled["when"] == leaf


EVENT_FIELD_RULES = [
    (
        'If the payee\'s account is "A-9", decline it as mule activity, and keep checking the rest.',
        {"fact": "event.counterparty.account_id", "op": "eq", "value": "A-9"},
    ),
    (
        'If the payee\'s bank is "DBBL", hold it as mule activity, and keep checking the rest.',
        {"fact": "event.counterparty.bank", "op": "eq", "value": "DBBL"},
    ),
    (
        'If the payee\'s name is "Karim", decline it as mule activity, and keep checking the rest.',
        {"fact": "event.counterparty.name", "op": "eq", "value": "Karim"},
    ),
    (
        'If the merchant category is "GROCERY", hold it as card testing, and keep checking the rest.',
        {"fact": "event.merchant.category", "op": "eq", "value": "GROCERY"},
    ),
    (
        'If the old device is "D-1", decline it as an account takeover, and keep checking the rest.',
        {"fact": "event.old_device_id", "op": "eq", "value": "D-1"},
    ),
    (
        'If the new device is "D-2", decline it as an account takeover, and keep checking the rest.',
        {"fact": "event.new_device_id", "op": "eq", "value": "D-2"},
    ),
    (
        'If the MFS agent is "AG-3", hold it as mule activity, and keep checking the rest.',
        {"fact": "event.agent_id", "op": "eq", "value": "AG-3"},
    ),
    (
        'If the customer\'s usual city is "Dhaka", decline it as mule activity, and keep checking the rest.',
        {"fact": "event.customer.home_geo", "op": "eq", "value": "Dhaka"},
    ),
    (
        'If the place where this event was made is "Chattogram", decline it as mule activity, and keep checking the rest.',
        {"fact": "event.geo", "op": "eq", "value": "Chattogram"},
    ),
    (
        'If the bill category is "ELECTRICITY", hold it as mule activity, and keep checking the rest.',
        {"fact": "event.biller_category", "op": "eq", "value": "ELECTRICITY"},
    ),
    (
        'If the salary was paid by "ACME", approve it with no fraud reason, and keep checking the rest.',
        {"fact": "event.source", "op": "eq", "value": "ACME"},
    ),
    (
        'If the incoming remittance came from "UAE", hold it as mule activity, and keep checking the rest.',
        {"fact": "event.source_country", "op": "eq", "value": "UAE"},
    ),
    (
        'If the password reset method is "CALL_CENTER", decline it as an account takeover, and keep checking the rest.',
        {"fact": "event.method", "op": "eq", "value": "CALL_CENTER"},
    ),
    (
        "If the ref seq is 3, decline it as mule activity, and keep checking the rest.",
        {"fact": "event.ref_seq", "op": "eq", "value": 3},
    ),
    (
        "If the event type is TRANSFER, decline it as mule activity, and keep checking the rest.",
        {"fact": "event.type", "op": "eq", "value": "TRANSFER"},
    ),
    (
        'If the account is "A-113", decline it as mule activity, and keep checking the rest.',
        {"fact": "event.account_id", "op": "eq", "value": "A-113"},
    ),
]


@pytest.mark.parametrize("text,leaf", EVENT_FIELD_RULES)
def test_event_field_phrases_compile(text, leaf):
    compiled = parse_rule_text(text)
    assert compiled is not None, text
    assert compiled["when"] == leaf


def test_every_feature_description_maps_to_its_keyword():
    """The table's plain-English column is written in the desk's style."""
    import re
    from pathlib import Path

    from app.compiler import _detect_fact

    table = Path(__file__).resolve().parent.parent / "app" / "keyword_table.md"
    mismatches = []
    for line in table.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\| (f\.[a-z0-9_]+) \| (.+?) \|", line)
        if not m:
            continue
        keyword, description = m.group(1), m.group(2)
        phrase = description.split(";")[0].rstrip(".")
        if phrase.startswith("Same"):
            continue
        # The table cannot express "including this one", so this alias is
        # indistinguishable from f.payers_60m here; rule-level tests cover it.
        if keyword == "f.senders_to_cp_60m":
            continue
        detected = _detect_fact(phrase)
        if detected != keyword:
            mismatches.append((keyword, detected, phrase))
    assert not mismatches, mismatches


def test_validate_parts_rejects_bad_values():
    assert _validate_parts({
        "when": {"fact": "event.amount", "op": "gte", "value": "60"},
        "then": {"decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": False},
        "stop": False,
    }) is None
    assert _validate_parts({
        "when": {"fact": "event.rail", "op": "contains_any", "value": [1]},
        "then": {"decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": False},
        "stop": False,
    }) is None
    assert _validate_parts({
        "when": {"fact": "event.amount", "op": "in", "value": 1},
        "then": {"decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": False},
        "stop": False,
    }) is None


def test_compile_ruleset_disabled_rule_not_in_facts():
    import asyncio

    rules = {
        "version": "R-1",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {"id": "R1", "priority": 10, "enabled": True, "text": "If the amount is 1 or more, decline it as card testing, and keep checking the rest."},
            {"id": "R2", "priority": 20, "enabled": False, "text": "If the account balance is 1 or more, hold it as mule activity, and keep checking the rest."},
        ],
    }
    compiled = asyncio.run(compile_ruleset(rules))
    assert compiled is not None
    # event.* is never included in response facts, and disabled rules are ignored.
    assert compiled.all_facts == []
    assert "account.balance" not in compiled.all_facts
