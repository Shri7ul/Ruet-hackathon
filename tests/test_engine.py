from app.common import MISSING
from app.engine import (
    CompiledRule,
    CompiledRuleset,
    aggregate,
    collect_fact_names,
    eval_condition,
    eval_leaf,
    evaluate,
    freeze_actions,
)


def test_eq_neq_type_strict():
    assert eval_leaf(1, "eq", 1) is True
    assert eval_leaf(True, "eq", 1) is False
    assert eval_leaf(1, "eq", True) is False
    assert eval_leaf("a", "eq", "A") is False
    assert eval_leaf("a", "neq", "A") is True
    assert eval_leaf(MISSING, "eq", 1) is False
    assert eval_leaf(MISSING, "neq", 1) is False
    assert eval_leaf(1, "neq", "1") is False
    assert eval_leaf(1, "neq", 1) is False


def test_numeric_ops_reject_booleans_and_strings():
    assert eval_leaf(5, "gt", 4) is True
    assert eval_leaf(5, "gte", 5) is True
    assert eval_leaf(5, "lt", 6) is True
    assert eval_leaf(5, "lte", 5) is True
    assert eval_leaf(True, "gt", 0) is False
    assert eval_leaf(5, "gt", False) is False
    assert eval_leaf("5", "gt", 4) is False
    assert eval_leaf(MISSING, "gt", 4) is False


def test_in_not_in_empty_and_type_mismatch():
    assert eval_leaf(1, "in", [1, 2]) is True
    assert eval_leaf(True, "in", [1]) is False
    assert eval_leaf(1, "in", []) is False
    assert eval_leaf(1, "not_in", []) is True
    assert eval_leaf(MISSING, "not_in", []) is False
    assert eval_leaf(1, "not_in", ["1"]) is True
    assert eval_leaf("a", "not_in", ["b", "c"]) is True


def test_contains_any_nfc_case_and_empty_string():
    assert eval_leaf("I got a CASH bonus", "contains_any", ["cash"]) is True
    assert eval_leaf("বোনাস পেয়েছি", "contains_any", ["বোনাস"]) is True
    assert eval_leaf("I got a cash bonus", "contains_any", ["CASH"]) is True
    assert eval_leaf("abc", "contains_any", []) is False
    assert eval_leaf("abc", "contains_any", [""]) is True
    assert eval_leaf(123, "contains_any", ["1"]) is False
    assert eval_leaf(MISSING, "contains_any", ["1"]) is False


def test_is_missing_and_not_over_missing():
    assert eval_leaf(MISSING, "is_missing", None) is True
    assert eval_leaf("", "is_missing", None) is False
    assert eval_leaf(0, "is_missing", None) is False
    resolve = lambda name: MISSING
    assert eval_condition({"not": {"fact": "f.x", "op": "eq", "value": 1}}, resolve) is True
    assert eval_condition({"all": []}, resolve) is True
    assert eval_condition({"any": []}, resolve) is False


def test_nested_all_any():
    resolve = lambda name: {"f.a": 5, "f.b": "x"}.get(name, MISSING)
    cond = {
        "all": [
            {"fact": "f.a", "op": "gte", "value": 5},
            {"any": [
                {"fact": "f.b", "op": "eq", "value": "y"},
                {"fact": "f.b", "op": "eq", "value": "x"},
            ]},
        ]
    }
    assert eval_condition(cond, resolve) is True


def rule(rule_id, priority, decision, reason, when, stop=False, freeze=False, enabled=True):
    return CompiledRule(
        id=rule_id,
        priority=priority,
        enabled=enabled,
        when=when,
        decision=decision,
        reason=reason,
        freeze=freeze,
        stop=stop,
    )


def test_aggregate_most_severe_reasons_and_order():
    matches = [
        rule("R1", 10, "HOLD", "ACCOUNT_TAKEOVER", {}),
        rule("R2", 20, "APPROVE", "NONE", {}),
        rule("R3", 30, "DECLINE", "MULE_ACTIVITY", {}),
        rule("R4", 40, "HOLD", "ACCOUNT_TAKEOVER", {}),
    ]
    decision, reasons, ids = aggregate(matches, "APPROVE", "NONE")
    assert decision == "DECLINE"
    assert reasons == ["MULE_ACTIVITY"]  # only the winning DECLINE rules
    assert ids == ["R1", "R2", "R3", "R4"]

    decision, reasons, ids = aggregate([], "HOLD", "NONE")
    assert (decision, reasons, ids) == ("HOLD", ["NONE"], [])


def test_aggregate_hold_beats_approve_and_filters_reasons():
    matches = [
        rule("R1", 10, "APPROVE", "NONE", {}),
        rule("R2", 20, "HOLD", "MULE_ACTIVITY", {}),
        rule("R3", 30, "APPROVE", "CARD_TESTING", {}),
    ]
    assert aggregate(matches, "APPROVE", "NONE") == (
        "HOLD", ["MULE_ACTIVITY"], ["R1", "R2", "R3"]
    )


def test_aggregate_all_none_reasons():
    matches = [rule("R1", 10, "APPROVE", "NONE", {})]
    assert aggregate(matches, "APPROVE", "NONE") == ("APPROVE", ["NONE"], ["R1"])


def test_stop_semantics_and_fact_collection():
    ruleset = CompiledRuleset(
        version="R",
        default_decision="APPROVE",
        default_reason="NONE",
        rules=[
            rule("R1", 10, "DECLINE", "MULE_ACTIVITY", {"all": [
                {"fact": "f.a", "op": "gte", "value": 1},
                {"fact": "event.amount", "op": "gte", "value": 1},
                {"any": [
                    {"fact": "f.b", "op": "eq", "value": True},
                    {"fact": "f.c", "op": "eq", "value": True},
                ]},
            ]}, stop=True),
            rule("R2", 20, "HOLD", "ACCOUNT_TAKEOVER", {"fact": "f.d", "op": "eq", "value": True}),
            rule("R3", 30, "DECLINE", "CARD_TESTING", {"fact": "f.e", "op": "eq", "value": True}, enabled=False),
            rule("R4", 40, "HOLD", "MULE_ACTIVITY", {"fact": "f.a", "op": "gte", "value": 2}),
        ],
    )
    assert collect_fact_names(ruleset) == ["f.a", "f.b", "f.c", "f.d"]

    matches = evaluate(ruleset, {"amount": 5}, {"f.a": 1, "f.b": True, "f.c": False, "f.d": True})
    assert [m.id for m in matches] == ["R1"]
    matches = evaluate(ruleset, {"amount": 5}, {"f.a": 2, "f.b": False, "f.c": False, "f.d": True})
    assert [m.id for m in matches] == ["R2", "R4"]


def test_freeze_action():
    matches = [rule("R1", 10, "DECLINE", "MULE_ACTIVITY", {}, freeze=True)]
    assert freeze_actions(matches, "DECLINE", "A-1") == [{"type": "FREEZE", "account_id": "A-1"}]
    assert freeze_actions(matches, "HOLD", "A-1") == []
    assert freeze_actions([rule("R2", 10, "HOLD", "MULE_ACTIVITY", {}, freeze=True)], "DECLINE", "A-1") == []
