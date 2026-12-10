"""30 fresh desk-style rule texts for the parser-vs-Groq cross-check.

Each entry is (name, text, expected compiled rule). The deterministic test
suite and scripts/tricky_smoke.py share this one table so that both layers are
checked against the same expectations.
"""

from __future__ import annotations


def leaf(fact, op="eq", value=None):
    return {"fact": fact, "op": op, "value": value}


def rule(when, decision="DECLINE", reason="MULE_ACTIVITY", freeze=False, stop=False):
    return {
        "when": when,
        "then": {"decision": decision, "reason": reason, "freeze": freeze},
        "stop": stop,
    }


TRICKY: list[tuple[str, str, dict]] = [
    # ---- quoted strings that contain keywords ---------------------------
    (
        "T01 quoted outcome phrase",
        'If the memo is "decline and hold the account", decline it as mule activity, and keep checking the rest.',
        rule(leaf("event.memo", value="decline and hold the account")),
    ),
    (
        "T02 quoted connectives in contains_any",
        'If the memo contains any of these, ignoring case: "or more", "and freeze the account", "not a fraud", '
        'approve it with no fraud reason, and keep checking the rest.',
        rule(leaf("event.memo", "contains_any", ["or more", "and freeze the account", "not a fraud"]),
             "APPROVE", "NONE"),
    ),
    (
        "T03 quoted boundary phrase",
        'If the memo is "50000 or more", hold it as card testing, and keep checking the rest.',
        rule(leaf("event.memo", value="50000 or more"), "HOLD", "CARD_TESTING"),
    ),
    (
        "T04 quoted outcome words in none of",
        'If the memo is none of these: "approve it", "keep checking the rest", '
        'decline it as an account takeover, and keep checking the rest.',
        rule(leaf("event.memo", "not_in", ["approve it", "keep checking the rest"]),
             reason="ACCOUNT_TAKEOVER"),
    ),
    (
        "T05 quoted apostrophe",
        "If the memo is \"it's a salary credit\", approve it with no fraud reason, and keep checking the rest.",
        rule(leaf("event.memo", value="it's a salary credit"), "APPROVE", "NONE"),
    ),
    (
        "T06 Bangla memo with keyword inside",
        'If the memo contains any of these, ignoring case: "ক্যাশ আউট", "বোনাস", '
        'hold it as mule activity, and keep checking the rest.',
        rule(leaf("event.memo", "contains_any", ["ক্যাশ আউট", "বোনাস"]), "HOLD"),
    ),
    (
        "T07 quoted reason word",
        'If the memo is "card testing", approve it with no fraud reason, and keep checking the rest.',
        rule(leaf("event.memo", value="card testing"), "APPROVE", "NONE"),
    ),
    (
        "T08 quoted freeze phrase",
        'If the memo is "freeze the account", decline it as card testing, and keep checking the rest.',
        rule(leaf("event.memo", value="freeze the account"), reason="CARD_TESTING"),
    ),
    (
        "T09 quoted stop phrase",
        "If the memo is \"don't check any further rules\", hold it as mule activity, and keep checking the rest.",
        rule(leaf("event.memo", value="don't check any further rules"), "HOLD"),
    ),
    # ---- negative and large numbers -------------------------------------
    (
        "T10 large negative balance",
        "If the account balance is less than -999, hold it as mule activity, and keep checking the rest.",
        rule(leaf("account.balance", "lt", -999), "HOLD"),
    ),
    (
        "T11 very large amount",
        "If the amount is at least 99999999999 Taka, decline it as an account takeover, and keep checking the rest.",
        rule(leaf("event.amount", "gte", 99999999999), reason="ACCOUNT_TAKEOVER"),
    ),
    (
        "T12 negative boundary",
        "If the account balance is -1 or more, approve it with no fraud reason, and keep checking the rest.",
        rule(leaf("account.balance", "gte", -1), "APPROVE", "NONE"),
    ),
    (
        "T13 negative neq",
        "If the amount is not equal to -5, decline it as card testing, and keep checking the rest.",
        rule(leaf("event.amount", "neq", -5), reason="CARD_TESTING"),
    ),
    (
        "T14 beyond 32 bits",
        "If the amount is more than 2147483647, decline it as mule activity, and keep checking the rest.",
        rule(leaf("event.amount", "gt", 2147483647)),
    ),
    # ---- one-element lists ----------------------------------------------
    (
        "T15 one-element in",
        'If the rail is one of these: "BEFTN", decline it as mule activity, and keep checking the rest.',
        rule(leaf("event.rail", "in", ["BEFTN"])),
    ),
    (
        "T16 one-element not_in Bangla",
        'If the memo is none of these: "বোনাস", hold it as mule activity, and keep checking the rest.',
        rule(leaf("event.memo", "not_in", ["বোনাস"]), "HOLD"),
    ),
    (
        "T17 one-of joined by and",
        'If the merchant country is one of "BD" and "IN", decline it as card testing, and keep checking the rest.',
        rule(leaf("event.merchant.country", "in", ["BD", "IN"]), reason="CARD_TESTING"),
    ),
    # ---- event types -----------------------------------------------------
    (
        "T18 bill payment type",
        "If it's a bill payment, hold it as card testing, and keep checking the rest.",
        rule(leaf("event.type", value="BILL_PAY"), "HOLD", "CARD_TESTING"),
    ),
    (
        "T19 incoming remittance type",
        "If it's an incoming remittance, approve it with no fraud reason, and keep checking the rest.",
        rule(leaf("event.type", value="REMITTANCE_IN"), "APPROVE", "NONE"),
    ),
    (
        "T20 login type with bool",
        "If both it's a login and the login succeeded, approve it with no fraud reason, and keep checking the rest.",
        rule({"all": [leaf("event.type", value="LOGIN"), leaf("event.success", value=True)]},
             "APPROVE", "NONE"),
    ),
    (
        "T21 card payment type",
        "If it's a card payment, decline it as card testing, and keep checking the rest.",
        rule(leaf("event.type", value="CARD_TXN"), reason="CARD_TESTING"),
    ),
    (
        "T22 MFS cash-out type",
        "If it's an MFS cash-out, hold it as mule activity, and keep checking the rest.",
        rule(leaf("event.type", value="MFS_CASHOUT"), "HOLD"),
    ),
    # ---- event fields ----------------------------------------------------
    (
        "T23 merchant id",
        'If the merchant is "M-9", decline it as card testing, and keep checking the rest.',
        rule(leaf("event.merchant.id", value="M-9"), reason="CARD_TESTING"),
    ),
    (
        "T24 MFS agent",
        'If the agent who paid the cash out is "AG-9", hold it as mule activity, and keep checking the rest.',
        rule(leaf("event.agent_id", value="AG-9"), "HOLD"),
    ),
    (
        "T25 saved payee bank",
        'If the saved payee\'s bank is "DBBL", decline it as mule activity, and keep checking the rest.',
        rule(leaf("event.beneficiary.bank", value="DBBL")),
    ),
    # ---- nested all / any three levels deep -----------------------------
    (
        "T26 nested any inside all inside all",
        'If both the amount is at least 1000 and either the rail is RTGS or both the memo is "x" and the payee is new, '
        'decline it as mule activity, and keep checking the rest.',
        rule({"all": [
            leaf("event.amount", "gte", 1000),
            {"any": [
                leaf("event.rail", value="RTGS"),
                {"all": [leaf("event.memo", value="x"), leaf("counterparty.is_new", value=True)]},
            ]},
        ]}),
    ),
    (
        "T27 nested all inside all with any",
        'If all of these: either the amount is at least 5000 or the rail is BEFTN, both the payee is new and the memo is "y", '
        'decline it as mule activity, and keep checking the rest.',
        rule({"all": [
            {"any": [leaf("event.amount", "gte", 5000), leaf("event.rail", value="BEFTN")]},
            {"all": [leaf("counterparty.is_new", value=True), leaf("event.memo", value="y")]},
        ]}),
    ),
    (
        "T28 not over nested group",
        'If it is not the case that either the payee is new or both the amount is at least 10000 and the rail is RTGS, '
        'hold it as mule activity, and keep checking the rest.',
        rule({"not": {"any": [
            leaf("counterparty.is_new", value=True),
            {"all": [leaf("event.amount", "gte", 10000), leaf("event.rail", value="RTGS")]},
        ]}}, "HOLD"),
    ),
    # ---- mixed enum and feature phrases ---------------------------------
    (
        "T29 age band enum",
        "If the customer is aged 60 or more, hold it as a social engineering scam, and keep checking the rest.",
        rule(leaf("event.customer.age_band", value="60+"), "HOLD", "SOCIAL_ENGINEERING_SCAM"),
    ),
    (
        "T30 segment enum with feature",
        "If the customer's segment is ELDERLY and the account balance is at most 100, decline it as a dormant reactivation, "
        "and keep checking the rest.",
        rule({"all": [leaf("event.customer.segment", value="ELDERLY"),
                      leaf("account.balance", "lte", 100)]},
             reason="DORMANT_REACTIVATION"),
    ),
]
