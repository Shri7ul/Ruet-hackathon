"""Regressions for the independent review (D1-D7).

Quoted strings are data only. Every case here was a real discrepancy found by
reading the two PDFs and compiling fresh desk-style rule texts.
"""

import pytest

from app.compiler import _validate_parts, parse_rule_text

OUTCOME = ", and keep checking the rest."


def leaf(fact, op="eq", value=None):
    return {"fact": fact, "op": op, "value": value}


def compiled(text):
    return _validate_parts(parse_rule_text(text))


# D3: a quoted value that is itself an outcome word must not become the outcome.
# D4: a quoted reason phrase must not overwrite the stated reason.
# D5: a quoted "freeze the account" must not set freeze.
QUOTED_KEYWORD_CASES = [
    (
        "D3 quoted decline",
        'If the memo is "decline", hold it as mule activity, and keep checking the rest.',
        {"when": leaf("event.memo", value="decline"),
         "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False},
         "stop": False},
    ),
    (
        "D4 quoted reason",
        'If the memo is "card testing", approve it with no fraud reason, and keep checking the rest.',
        {"when": leaf("event.memo", value="card testing"),
         "then": {"decision": "APPROVE", "reason": "NONE", "freeze": False},
         "stop": False},
    ),
    (
        "D5 quoted freeze",
        'If the memo is "freeze the account", decline it as card testing, and keep checking the rest.',
        {"when": leaf("event.memo", value="freeze the account"),
         "then": {"decision": "DECLINE", "reason": "CARD_TESTING", "freeze": False},
         "stop": False},
    ),
    (
        "quoted connectives in a list",
        'If the memo contains any of these, ignoring case: "and", "or", "not", '
        '"freeze the account", decline it as mule activity, and keep checking the rest.',
        {"when": leaf("event.memo", "contains_any",
                      ["and", "or", "not", "freeze the account"]),
         "then": {"decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": False},
         "stop": False},
    ),
    (
        "quoted fact phrase",
        'If the memo is "the merchant is RTGS and the rail is BEFTN", '
        'hold it as mule activity, and keep checking the rest.',
        {"when": leaf("event.memo", value="the merchant is RTGS and the rail is BEFTN"),
         "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False},
         "stop": False},
    ),
]


@pytest.mark.parametrize("name,text,expected", QUOTED_KEYWORD_CASES, ids=[c[0] for c in QUOTED_KEYWORD_CASES])
def test_quoted_keywords_are_data_only(name, text, expected):
    assert compiled(text) == expected


# D1: an explicitly named type is never coerced to the fact's own type.
TYPED_VALUE_CASES = [
    (
        "number named on a boolean fact",
        "If whether the payee is new equals the number 1, decline it as mule activity, and keep checking the rest.",
        leaf("counterparty.is_new", value=1),
    ),
    (
        "number named in neq",
        "If the amount is not equal to the number 1, decline it as card testing, and keep checking the rest.",
        leaf("event.amount", "neq", 1),
    ),
    (
        "string named on a numeric fact",
        'If the amount is the string "7000", decline it as card testing, and keep checking the rest.',
        leaf("event.amount", value="7000"),
    ),
    (
        "string named on a string fact",
        'If the memo is the string "7000", hold it as mule activity, and keep checking the rest.',
        leaf("event.memo", value="7000"),
    ),
    (
        "null named as a value",
        "If the memo is null, hold it as mule activity, and keep checking the rest.",
        leaf("event.memo", value=None),
    ),
    (
        "false named as a value",
        "If whether the login worked is false, hold it as mule activity, and keep checking the rest.",
        leaf("event.success", value=False),
    ),
    (
        "missing or null is still is_missing",
        "If the memo of the latest earlier transfer of the same account is missing or null, "
        "hold it as mule activity, and keep checking the rest.",
        leaf("f.last_memo", "is_missing", None),
    ),
    (
        "null in a feature phrase is not a value",
        "If the sum of amounts sent to a payee with first_seen missing or null in the 90 minutes before "
        "this event is at least 50000 Taka, hold it as mule activity, and keep checking the rest.",
        leaf("f.out_new_sum_90m", "gte", 50000),
    ),
]


@pytest.mark.parametrize("name,text,leaf_expected", TYPED_VALUE_CASES, ids=[c[0] for c in TYPED_VALUE_CASES])
def test_explicitly_typed_values_keep_their_type(name, text, leaf_expected):
    assert compiled(text)["when"] == leaf_expected


# D2: and/or inside a list of values belong to the list, not to a condition group.
LIST_VALUE_CASES = [
    (
        "one of with and",
        'If the rail is one of "RTGS" and "BEFTN", decline it as mule activity, and keep checking the rest.',
        leaf("event.rail", "in", ["RTGS", "BEFTN"]),
    ),
    (
        "one of with or",
        'If the rail is one of "RTGS" or "BEFTN", decline it as mule activity, and keep checking the rest.',
        leaf("event.rail", "in", ["RTGS", "BEFTN"]),
    ),
    (
        "one of with comma and and",
        "If the rail is one of RTGS, NPSB and BEFTN, decline it as mule activity, and keep checking the rest.",
        leaf("event.rail", "in", ["RTGS", "NPSB", "BEFTN"]),
    ),
    (
        "none of with and",
        'If the memo is none of "decline", "hold" and "approve", hold it as mule activity, and keep checking the rest.',
        leaf("event.memo", "not_in", ["decline", "hold", "approve"]),
    ),
    (
        "list followed by a real condition",
        "If the rail is one of RTGS and the amount is at least 1000, decline it as mule activity, and keep checking the rest.",
        {"all": [leaf("event.rail", "in", ["RTGS"]), leaf("event.amount", "gte", 1000)]},
    ),
]


@pytest.mark.parametrize("name,text,leaf_expected", LIST_VALUE_CASES, ids=[c[0] for c in LIST_VALUE_CASES])
def test_list_values_joined_by_and_or(name, text, leaf_expected):
    assert compiled(text)["when"] == leaf_expected


# D6/D7: plain names from the keyword table are recognised in conditions.
KEYWORD_NAME_CASES = [
    (
        "D6 merchant by meaning",
        'If the merchant is "M-1", decline it as card testing, and keep checking the rest.',
        leaf("event.merchant.id", value="M-1"),
    ),
    (
        "D7 salary credit by plain name",
        "If it's a salary credit, approve it with no fraud reason, and keep checking the rest.",
        leaf("event.type", value="SALARY_CREDIT"),
    ),
]


@pytest.mark.parametrize("name,text,leaf_expected", KEYWORD_NAME_CASES, ids=[c[0] for c in KEYWORD_NAME_CASES])
def test_keyword_table_plain_names(name, text, leaf_expected):
    assert compiled(text)["when"] == leaf_expected
