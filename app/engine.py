"""Rule evaluation and decision aggregation."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable

from .common import MISSING, get_path, is_number, type_tag

SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


@dataclass
class CompiledRule:
    id: str
    priority: int
    enabled: bool
    when: dict
    decision: str
    reason: str
    freeze: bool
    stop: bool
    text: str = ""


@dataclass
class CompiledRuleset:
    version: str
    default_decision: str
    default_reason: str
    rules: list[CompiledRule]
    all_facts: list[str] = field(default_factory=list)


def json_equal(a: Any, b: Any) -> bool:
    """Deep JSON equality with strict types (true != 1)."""
    ta, tb = type_tag(a), type_tag(b)
    if ta != tb:
        return False
    if isinstance(a, bool):
        return a is b
    if isinstance(a, list):
        if len(a) != len(b):
            return False
        return all(json_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        if set(a.keys()) != set(b.keys()):
            return False
        return all(json_equal(a[k], b[k]) for k in a)
    return a == b


def _norm_text(value: str) -> str:
    return unicodedata.normalize("NFC", value).lower()


def eval_leaf(fact: Any, op: str, value: Any) -> bool:
    if op == "is_missing":
        return fact is MISSING
    if fact is MISSING:
        return False

    if op == "eq":
        return json_equal(fact, value)
    if op == "neq":
        # Type mismatch is false, not true (statement section 5).
        if type_tag(fact) != type_tag(value):
            return False
        return not json_equal(fact, value)
    if op in {"gt", "gte", "lt", "lte"}:
        if not is_number(fact) or not is_number(value):
            return False
        if op == "gt":
            return fact > value
        if op == "gte":
            return fact >= value
        if op == "lt":
            return fact < value
        return fact <= value
    if op in {"in", "not_in"}:
        if not isinstance(value, list):
            return False
        found = any(json_equal(fact, element) for element in value)
        return found if op == "in" else not found
    if op == "contains_any":
        if not isinstance(fact, str) or not isinstance(value, list):
            return False
        haystack = _norm_text(fact)
        for element in value:
            if not isinstance(element, str):
                continue
            needle = _norm_text(element)
            if needle == "" or needle in haystack:
                return True
        return False
    return False


def eval_condition(cond: dict, resolve) -> bool:
    if not isinstance(cond, dict):
        return False
    if "all" in cond:
        children = cond.get("all")
        if not isinstance(children, list):
            return False
        return all(eval_condition(child, resolve) for child in children)
    if "any" in cond:
        children = cond.get("any")
        if not isinstance(children, list):
            return False
        return any(eval_condition(child, resolve) for child in children)
    if "not" in cond:
        return not eval_condition(cond["not"], resolve)
    fact_name = cond.get("fact")
    op = cond.get("op")
    if not isinstance(fact_name, str) or not isinstance(op, str):
        return False
    return eval_leaf(resolve(fact_name), op, cond.get("value"))


def _walk_facts(cond: dict, out: list[str], seen: set[str]) -> None:
    if not isinstance(cond, dict):
        return
    if "all" in cond and isinstance(cond["all"], list):
        for child in cond["all"]:
            _walk_facts(child, out, seen)
        return
    if "any" in cond and isinstance(cond["any"], list):
        for child in cond["any"]:
            _walk_facts(child, out, seen)
        return
    if "not" in cond:
        _walk_facts(cond["not"], out, seen)
        return
    fact_name = cond.get("fact")
    if not isinstance(fact_name, str):
        return
    if fact_name.startswith("event."):
        return
    if fact_name not in seen:
        seen.add(fact_name)
        out.append(fact_name)


def ordered_rules(ruleset: CompiledRuleset) -> list[CompiledRule]:
    enabled = [rule for rule in ruleset.rules if rule.enabled]
    return sorted(enabled, key=lambda rule: (rule.priority, rule.id))


def collect_fact_names(ruleset: CompiledRuleset) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for rule in ordered_rules(ruleset):
        _walk_facts(rule.when, out, seen)
    return out


def evaluate(ruleset: CompiledRuleset, event: dict, fact_values: dict[str, Any]) -> list[CompiledRule]:
    def resolve(name: str) -> Any:
        if name.startswith("event."):
            return get_path(event, name[6:])
        return fact_values.get(name, MISSING)

    matches: list[CompiledRule] = []
    for rule in ordered_rules(ruleset):
        if eval_condition(rule.when, resolve):
            matches.append(rule)
            if rule.stop:
                break
    return matches


def aggregate(matches: Iterable[CompiledRule], default_decision: str, default_reason: str):
    """The one isolated place where multi-rule aggregation lives.

    Most severe decision wins (DECLINE > HOLD > APPROVE). reason_codes come
    only from matched rules whose decision is that winning decision, in
    evaluation order, de-duplicated, dropping NONE when a real reason exists.
    """
    matched = list(matches)
    if not matched:
        return default_decision, [default_reason], []

    decision = max((rule.decision for rule in matched), key=lambda d: SEVERITY.get(d, 0))
    reasons: list[str] = []
    for rule in matched:
        if rule.decision != decision:
            continue
        if rule.reason not in reasons:
            reasons.append(rule.reason)
    if any(reason != "NONE" for reason in reasons):
        reasons = [reason for reason in reasons if reason != "NONE"]
    if not reasons:
        reasons = ["NONE"]
    return decision, reasons, [rule.id for rule in matched]


def freeze_actions(matches: Iterable[CompiledRule], final_decision: str, account_id: str) -> list[dict]:
    if final_decision != "DECLINE":
        return []
    for rule in matches:
        if rule.decision == "DECLINE" and rule.freeze:
            return [{"type": "FREEZE", "account_id": account_id}]
    return []
