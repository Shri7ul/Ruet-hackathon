"""Regressions for the six groups (G1-G6) of the second independent review.

Every original reviewer text is kept verbatim, plus additional paraphrases in
the desk style (Rule Language 1.7).
"""

import pytest

from app.compiler import (
    _choose_compilation,
    _is_strict_valid,
    _validate_parts,
    parse_rule_text,
)


def leaf(fact, op="eq", value=None):
    return {"fact": fact, "op": op, "value": value}


def compiled(text):
    return _validate_parts(parse_rule_text(text))


def case(name, text, fact, op, value, decision="APPROVE", reason="NONE", stop=False):
    return (
        name,
        text,
        {
            "when": leaf(fact, op, value),
            "then": {"decision": decision, "reason": reason, "freeze": False},
            "stop": stop,
        },
    )


# G1 — a filter threshold inside the feature phrase is not the comparison.
G1_CASES = [
    case(
        "G1 reviewer dev_big is 2 or more",
        "If the number of transfers or MFS cash-outs of the same device whose amount is at least 10000 "
        "in the 60 minutes before this event is 2 or more, decline it as mule activity, and keep checking the rest.",
        "f.dev_big_60m", "gte", 2, decision="DECLINE", reason="MULE_ACTIVITY",
    ),
    case(
        "G1 reviewer dev_big more than 3",
        "If the number of transfers or MFS cash-outs of the same device whose amount is at least 10000 "
        "in the 60 minutes before this event is more than 3, approve it with no fraud reason, and keep checking the rest.",
        "f.dev_big_60m", "gt", 3,
    ),
    case(
        "G1 reviewer small_card more than 3",
        "If the number of card payments of the same card with amount at most 100 "
        "in the 10 minutes before this event is more than 3, approve it with no fraud reason, and keep checking the rest.",
        "f.small_card_10m", "gt", 3,
    ),
    case(
        "G1 dev_big filter=false style",
        "If the number of transfers or MFS cash-outs made from the same device with amount of 10000 Taka or more "
        "in the last 60 minutes is at least 4, hold it for the analysts as card testing, and keep checking the rest.",
        "f.dev_big_60m", "gte", 4, decision="HOLD", reason="CARD_TESTING",
    ),
    case(
        "G1 dev_big whose event.success filter",
        "If the number of transfers or MFS cash-outs from the same device whose amount is at least 10000 "
        "in the 60 minutes before this event is exactly 5, decline it as mule activity, and keep checking the rest.",
        "f.dev_big_60m", "eq", 5, decision="DECLINE", reason="MULE_ACTIVITY",
    ),
    case(
        "G1 small_card with amount below filter",
        "If the number of card payments of the same card whose amount is at most 100 "
        "in the 10 minutes before this one is 2 or more, hold it for the analysts as card testing, and keep checking the rest.",
        "f.small_card_10m", "gte", 2, decision="HOLD", reason="CARD_TESTING",
    ),
    case(
        "G1 small_card at most filter then at least comparison",
        "If the number of card payments of the same card with amount no more than 100 Taka "
        "in the 10 minutes before this one is at least 6, approve it with no fraud reason, and keep checking the rest.",
        "f.small_card_10m", "gte", 6,
    ),
    case(
        "G1 small_card no-more-than comparison",
        "If the number of card payments of the same card with amount at most 100 Taka "
        "in the 10 minutes before this one is no more than 5, approve it with no fraud reason, and keep checking the rest.",
        "f.small_card_10m", "lte", 5,
    ),
]

# G2 — f.cust_amt_60m with reordered / paraphrased transfer+login wording.
G2_CASES = [
    case(
        "G2 reviewer logins or transfers",
        "If the sum of amounts over the logins or transfers of the same customer "
        "in the 60 minutes before this event is at most 1000 Taka, approve it with no fraud reason, and keep checking the rest.",
        "f.cust_amt_60m", "lte", 1000,
    ),
    case(
        "G2 reviewer sent or logged in",
        "If the sum of amounts sent or logged in by this customer in the 60 minutes before this one "
        "is more than 50000 Taka, hold it for the analysts as card testing, and don't check any further rules.",
        "f.cust_amt_60m", "gt", 50000, decision="HOLD", reason="CARD_TESTING", stop=True,
    ),
    case(
        "G2 logged in or sent",
        "If the total amount logged in or sent by the same customer in the last 60 minutes "
        "is 75000 Taka or more, decline it as mule activity, and keep checking the rest.",
        "f.cust_amt_60m", "gte", 75000, decision="DECLINE", reason="MULE_ACTIVITY",
    ),
    case(
        "G2 transfers and logins",
        "If the sum of the amounts of transfers and logins of this customer in the 60 minutes before this event "
        "is less than 200 Taka, approve it with no fraud reason, and keep checking the rest.",
        "f.cust_amt_60m", "lt", 200,
    ),
    case(
        "G2 login or transfer singular",
        "If the sum of amounts over a login or transfer by this customer in the 60 minutes before this one "
        "is more than 30000 Taka, hold it for the analysts as card testing, and keep checking the rest.",
        "f.cust_amt_60m", "gt", 30000, decision="HOLD", reason="CARD_TESTING",
    ),
]

# G3 — every "the current event also counts" phrasing selects the right variant.
G3_CASES = [
    case(
        "G3 reviewer counting this one",
        "If the total amount of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) "
        "from this account in the 30 minutes before this one, counting this one, is more than 100000 Taka, "
        "hold it for the analysts as card testing, and don't check any further rules.",
        "f.out_sum_30m_inc", "gt", 100000, decision="HOLD", reason="CARD_TESTING", stop=True,
    ),
    case(
        "G3 reviewer including this event",
        "If the sum of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) "
        "from the same account in the 30 minutes before this event, including this event, is at most 1000 Taka, "
        "approve it with no fraud reason, and keep checking the rest.",
        "f.out_sum_30m_inc", "lte", 1000,
    ),
    case(
        "G3 with this one",
        "If the total amount of outgoing payments from this account in the 30 minutes before this one, "
        "with this one, is at least 5 Taka, approve it with no fraud reason, and keep checking the rest.",
        "f.out_sum_30m_inc", "gte", 5,
    ),
    case(
        "G3 not counting this one stays non-inc",
        "If the sum of outgoing payments from this account in the 30 minutes before this event, "
        "not counting this one, is 7 or more, approve it with no fraud reason, and keep checking the rest.",
        "f.out_sum_30m", "gte", 7,
    ),
    case(
        "G3 card_max including this one",
        "If the largest amount among card payments of the same card in the 120 minutes before this event, "
        "including this one, is 5000 Taka or more, decline it as card testing, and keep checking the rest.",
        "f.card_max_120m", "gte", 5000, decision="DECLINE", reason="CARD_TESTING",
    ),
    case(
        "G3 senders_to_cp counting this one",
        "If the number of different senders who sent money to this payee in the 60 minutes before this event, "
        "counting this one, is more than 4, hold it for the analysts as mule activity, and keep checking the rest.",
        "f.senders_to_cp_60m", "gt", 4, decision="HOLD", reason="MULE_ACTIVITY",
    ),
]

# G4 — singular/plural payment-kind lists stay one feature phrase.
G4_CASES = [
    case(
        "G4 reviewer singular quoted memo",
        "If the memo of the latest earlier transfer or MFS cash-out of the same account is \"Rent\", "
        "decline it as mule activity, and keep checking the rest.",
        "f.last_out_memo", "eq", "Rent", decision="DECLINE", reason="MULE_ACTIVITY",
    ),
    case(
        "G4 reviewer singular missing memo",
        "If the memo of the last earlier transfer or MFS cash-out of this account is missing or null, "
        "hold it for the analysts as card testing, and keep checking the rest.",
        "f.last_out_memo", "is_missing", None, decision="HOLD", reason="CARD_TESTING",
    ),
    case(
        "G4 plural cash-out list",
        "If the memo of the latest earlier transfers or MFS cash-outs of the same account is \"Salary\", "
        "approve it with no fraud reason, and keep checking the rest.",
        "f.last_out_memo", "eq", "Salary",
    ),
    case(
        "G4 reversed cash-out or transfer",
        "If the memo of the last earlier MFS cash-out or transfer of this account is \"Fee\", "
        "decline it as mule activity, and keep checking the rest.",
        "f.last_out_memo", "eq", "Fee", decision="DECLINE", reason="MULE_ACTIVITY",
    ),
    case(
        "G4 four kinds with Oxford comma",
        "If the number of outgoing payments (transfers, MFS cash-outs, card payments, and bill payments) "
        "from this account in the 10 minutes before this one is 3 or more, "
        "approve it with no fraud reason, and keep checking the rest.",
        "f.out_count_10m", "gte", 3,
    ),
]

# G5 — one failed-login wording helper across all four failed-login facts.
G5_CASES = [
    case(
        "G5 reviewer unsuccessful device logins",
        "If the number of unsuccessful logins from this device in the 30 minutes before this one "
        "is at most 1, hold it for the analysts as card testing, and don't check any further rules.",
        "f.dev_fail_30m", "lte", 1, decision="HOLD", reason="CARD_TESTING", stop=True,
    ),
    case(
        "G5 device logins that did not succeed",
        "If the number of logins that did not succeed from this device in the 30 minutes before this one "
        "is more than 2, approve it with no fraud reason, and keep checking the rest.",
        "f.dev_fail_30m", "gt", 2,
    ),
    case(
        "G5 device logins not successful",
        "If the number of logins that were not successful from this device in the 30 minutes before this one "
        "is 4 or more, approve it with no fraud reason, and keep checking the rest.",
        "f.dev_fail_30m", "gte", 4,
    ),
    case(
        "G5 failed_25m shares the wording",
        "If the number of unsuccessful logins from the same customer in the 25 minutes before this one "
        "is 3 or more, approve it with no fraud reason, and keep checking the rest.",
        "f.failed_25m", "gte", 3,
    ),
    case(
        "G5 failed_logins_30m shares the wording",
        "If the number of logins that did not succeed in the last 30 minutes is 5 or more, "
        "approve it with no fraud reason, and keep checking the rest.",
        "f.failed_logins_30m", "gte", 5,
    ),
    case(
        "G5 mins_since_fail shares the wording",
        "If the last login that did not succeed by this customer was 10 minutes ago or less, "
        "hold it for the analysts as card testing, and keep checking the rest.",
        "f.mins_since_fail", "lte", 10, decision="HOLD", reason="CARD_TESTING",
    ),
]

# G6 — f.payers_60m from noun-only phrasings, plus confusable senders windows.
G6_CASES = [
    case(
        "G6 reviewer different payers",
        "If the number of different payers of this payee account in the 60 minutes before this one "
        "is at most 2, hold it for the analysts as card testing, and don't check any further rules.",
        "f.payers_60m", "lte", 2, decision="HOLD", reason="CARD_TESTING", stop=True,
    ),
    case(
        "G6 number of payers",
        "If the number of payers of this payee in the 60 minutes before this event is more than 5, "
        "approve it with no fraud reason, and keep checking the rest.",
        "f.payers_60m", "gt", 5,
    ),
    case(
        "G6 distinct accounts that paid this payee",
        "If the number of distinct accounts that paid this payee in the 60 minutes before this one "
        "is 4 or more, decline it as mule activity, and keep checking the rest.",
        "f.payers_60m", "gte", 4, decision="DECLINE", reason="MULE_ACTIVITY",
    ),
    case(
        "G6 cp_senders_30m stays distinct",
        "If the number of different senders who sent money to this payee in the 30 minutes before this one "
        "is at most 3, hold it for the analysts as mule activity, and keep checking the rest.",
        "f.cp_senders_30m", "lte", 3, decision="HOLD", reason="MULE_ACTIVITY",
    ),
    case(
        "G6 senders_15m stays distinct",
        "If the number of different senders in the 15 minutes before this event is 6 or more, "
        "approve it with no fraud reason, and keep checking the rest.",
        "f.senders_15m", "gte", 6,
    ),
]

ALL_CASES = G1_CASES + G2_CASES + G3_CASES + G4_CASES + G5_CASES + G6_CASES


@pytest.mark.parametrize("name,text,expected", ALL_CASES, ids=[c[0] for c in ALL_CASES])
def test_second_review_case(name, text, expected):
    assert compiled(text) == expected, name


# Runtime resolution policy when the deterministic parser and Groq disagree.
def _parts(fact, op="gte", value=1, decision="APPROVE"):
    return {
        "when": leaf(fact, op, value),
        "then": {"decision": decision, "reason": "NONE", "freeze": False},
        "stop": False,
    }


def test_policy_null_side_loses():
    assert _choose_compilation("t", None, _parts("event.amount")) == _parts("event.amount")
    assert _choose_compilation("t", _parts("event.amount"), None) == _parts("event.amount")


def test_policy_unknown_side_loses():
    det = _parts("unknown.deadbeef")
    llm = _parts("event.amount")
    assert _choose_compilation("t", det, llm) == llm
    assert _choose_compilation("t", llm, det) == llm


def test_policy_both_valid_non_feature_uses_deterministic():
    det = _parts("event.amount", "gte", 2)
    llm = _parts("event.amount", "gt", 3)
    assert _choose_compilation("t", det, llm) == det


def test_policy_feature_question_prefers_strict_valid_llm():
    text = "outgoing payments in the 30 minutes before this one, including this one"
    det = _parts("f.out_sum_30m", "gte", 2)
    llm = _parts("f.out_sum_30m_inc", "gte", 2)
    assert _choose_compilation(text, det, llm) == llm


def test_policy_feature_question_rejects_off_table_llm():
    text = "outgoing payments in the 30 minutes before this one"
    det = _parts("f.out_sum_30m", "gte", 2)
    llm = _parts("f.made_up_window", "gte", 2)
    assert not _is_strict_valid(llm, text)
    assert _choose_compilation(text, det, llm) == det


def test_policy_rejects_llm_with_wrong_window():
    text = "different senders in the 15 minutes before this event"
    det = _parts("f.senders_15m", "gte", 2)
    llm = _parts("f.cp_senders_30m", "gte", 2)
    assert not _is_strict_valid(llm, text)
    assert _choose_compilation(text, det, llm) == det


def test_policy_both_invalid_uses_deterministic():
    det = _parts("unknown.aaa")
    llm = _parts("unknown.bbb")
    assert _choose_compilation("t", det, llm) == det
