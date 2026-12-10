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
