"""Regressions for the six groups (G1-G6) of the second independent review.

Every original reviewer text is kept verbatim, plus additional paraphrases in
the desk style (Rule Language 1.7).
"""

import pytest

from app.compiler import _validate_parts, parse_rule_text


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

ALL_CASES = G1_CASES + G2_CASES


@pytest.mark.parametrize("name,text,expected", ALL_CASES, ids=[c[0] for c in ALL_CASES])
def test_second_review_case(name, text, expected):
    assert compiled(text) == expected, name
