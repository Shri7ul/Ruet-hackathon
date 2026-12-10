"""English rule compiler.

Two layers:
1. A deterministic parser for the desk's published conventions (fast, offline).
2. A Groq OpenAI-compatible LLM fallback for anything the parser cannot parse.

Compiled rules are cached by sha256(text). A whole ruleset is compiled in
parallel with a hard ~6 s budget.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import unicodedata
from collections import deque
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import httpx

from .common import MISSING
from .engine import CompiledRule, CompiledRuleset, collect_fact_names
from .features import LATEST_SPECS, WINDOW_SPECS

logger = logging.getLogger("nightwatch.compiler")

# Every double-quoted span is replaced by an opaque token before any keyword
# scanning. Quoted content is data only: it can never be read as an outcome,
# reason, freeze/stop phrase, operator, event type or fact name.
_QUOTE_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')
_QUOTE_TOKEN_RE = re.compile(r"__NWQUOTE(\d+)__")
_QUOTED_CONTEXT: ContextVar[dict[str, str]] = ContextVar("nightwatch_quoted", default={})

DECISIONS = {"APPROVE", "HOLD", "DECLINE"}
REASONS = {
    "ACCOUNT_TAKEOVER",
    "MULE_ACTIVITY",
    "SOCIAL_ENGINEERING_SCAM",
    "CARD_TESTING",
    "DORMANT_REACTIVATION",
    "NONE",
}
OPS = {"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"}

BUILTIN_FACTS = {
    "account.balance",
    "txn.hour",
    "txn.geo_is_home",
    "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new",
    "counterparty.first_seen_days",
    "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
}
KNOWN_FEATURES = set(WINDOW_SPECS) | set(LATEST_SPECS)
KNOWN_FACTS = BUILTIN_FACTS | KNOWN_FEATURES

# Plain names of every event type, as the desk says them ("it's a ...",
# "this is an ...", "the event is a ..."). The same table supplies the enum
# value once event.type has been detected.
_EVENT_START = r"(?:it'?s|this is|the event is|the event type is)\s+(?:an?\s+)?"
EVENT_TYPE_ALIASES: tuple[tuple[str, str], ...] = (
    (rf"{_EVENT_START}login", "LOGIN"),
    (rf"{_EVENT_START}device change", "DEVICE_CHANGE"),
    (rf"{_EVENT_START}SIM swap", "SIM_SWAP"),
    (rf"{_EVENT_START}password reset", "PASSWORD_RESET"),
    (rf"{_EVENT_START}beneficiary add", "BENEFICIARY_ADD"),
    (rf"{_EVENT_START}transfer", "TRANSFER"),
    (rf"{_EVENT_START}MFS cash-?out", "MFS_CASHOUT"),
    (rf"{_EVENT_START}card payment", "CARD_TXN"),
    (rf"{_EVENT_START}bill payment", "BILL_PAY"),
    (rf"{_EVENT_START}salary credit", "SALARY_CREDIT"),
    (rf"{_EVENT_START}(?:incoming )?remittance", "REMITTANCE_IN"),
    (rf"{_EVENT_START}analyst verdict", "ANALYST_VERDICT"),
    (rf"{_EVENT_START}rules update", "RULES_UPDATE"),
    (rf"{_EVENT_START}session start", "SESSION_START"),
    (rf"{_EVENT_START}session end", "SESSION_END"),
)

# Additional plain-English spellings of event fields. These run after the
# more specific built-in/feature rules, so they only fill genuine gaps.
EVENT_FIELD_ALIASES: tuple[tuple[str, str], ...] = (
    (r"the merchant(?:'s)? id|the merchant\b(?!\s+(?:category|country|sells))", "event.merchant.id"),
    (r"what the merchant sells|merchant category|category of the merchant", "event.merchant.category"),
    (r"the merchant(?:'s)? country|merchant country", "event.merchant.country"),
    (r"the card used|card id|the card\b(?! payment)", "event.card_id"),
    (r"(?:the )?(?:mfs )?agent (?:who|that) paid|agent id|the mfs agent", "event.agent_id"),
    (r"biller category|what kind of bill|kind of bill", "event.biller_category"),
    (r"who paid the salary|salary source|salary was paid by", "event.source"),
    (r"where the (?:incoming )?remittance came from|remittance source country|the remittance came from", "event.source_country"),
    (r"reset method|how the password was reset|password reset method", "event.method"),
    (r"whether the login (?:worked|succeeded)|login success|the login (?:worked|succeeded|was successful)", "event.success"),
    (r"the account saved as a payee|saved beneficiary|beneficiary account", "event.beneficiary.account_id"),
    (r"the saved payee'?s bank|beneficiary bank", "event.beneficiary.bank"),
    (r"the saved payee'?s name|beneficiary name", "event.beneficiary.name"),
    (r"the seq (?:of|the earlier event)|analyst verdict (?:refers|is about)|ref seq", "event.ref_seq"),
    (r"the verdict|verdict is", "event.verdict"),
    (r"the payee account|payee'?s? account", "event.counterparty.account_id"),
    (r"bank of the payee|payee'?s? bank", "event.counterparty.bank"),
    (r"name of the payee|payee'?s? name", "event.counterparty.name"),
    (r"the date (?:this customer )?first paid this payee|first paid this payee", "event.counterparty.first_seen"),
    (r"the customer'?s identifier|customer id", "event.customer.id"),
    (r"days since the account was opened|the account has been open for \d+ days", "event.customer.account_age_days"),
    (r"days since (?:the customer was )?last active|last active days", "event.customer.last_active_days"),
    (r"the customer'?s average monthly out|average monthly outgoing amount", "event.customer.avg_monthly_out"),
    (r"the home (?:city|district)|usual (?:city|district)", "event.customer.home_geo"),
    (r"the device used|device used", "event.device_id"),
    (r"where the transaction was made|the place where (?:this|the) transaction was made", "event.geo"),
    (r"the free text on the (?:transfer|cash-out)|the transfer memo", "event.memo"),
    (r"the customer'?s own account", "event.account_id"),
    (r"the money amount|taka amount", "event.amount"),
    (r"the device before the (?:device )?change", "event.old_device_id"),
    (r"the device after the (?:device )?change", "event.new_device_id"),
    (r"what the customer could still spend", "account.balance"),
    (r"the dhaka hour", "txn.hour"),
    (r"the percentage of the monthly average", "txn.amount_pct_of_monthly_avg"),
    (r"days since first paid this payee|how many days ago the customer first paid this payee", "counterparty.first_seen_days"),
    (r"minutes since (?:this payee was|the customer last added this payee as) a beneficiary", "counterparty.mins_since_beneficiary_add"),
    (r"the payee is a confirmed fraudster", "counterparty.confirmed_fraud"),
)

EVENT_FIELDS = {
    "event.type",
    "event.amount",
    "event.account_id",
    "event.customer.id",
    "event.customer.segment",
    "event.customer.age_band",
    "event.customer.account_age_days",
    "event.customer.last_active_days",
    "event.customer.avg_monthly_out",
    "event.customer.home_geo",
    "event.geo",
    "event.device_id",
    "event.rail",
    "event.memo",
    "event.counterparty.account_id",
    "event.counterparty.bank",
    "event.counterparty.name",
    "event.counterparty.first_seen",
    "event.agent_id",
    "event.card_id",
    "event.merchant.id",
    "event.merchant.category",
    "event.merchant.country",
    "event.entry_mode",
    "event.biller_category",
    "event.source",
    "event.source_country",
    "event.success",
    "event.old_device_id",
    "event.new_device_id",
    "event.method",
    "event.beneficiary.account_id",
    "event.beneficiary.bank",
    "event.beneficiary.name",
    "event.ref_seq",
    "event.verdict",
}

# Compact prompt: the free Groq tier allows 8000 tokens/minute, so the system
# prompt must stay small enough to compile a multi-rule ruleset. The full table
# lives in app/keyword_table.md for humans and tests.
COMPACT_TABLE = """EVENT FIELDS
event.type EXACT enum from plain name: login=LOGIN, device change=DEVICE_CHANGE, SIM swap=SIM_SWAP, password reset=PASSWORD_RESET, beneficiary add=BENEFICIARY_ADD, transfer=TRANSFER, MFS cash-out=MFS_CASHOUT, card payment=CARD_TXN, bill payment=BILL_PAY, salary credit=SALARY_CREDIT, incoming remittance=REMITTANCE_IN, analyst verdict=ANALYST_VERDICT, rules update=RULES_UPDATE, session start=SESSION_START, session end=SESSION_END. "it's a card payment" is event.type CARD_TXN, never entry_mode
event.amount money amount (Taka); event.account_id customer's own account
event.customer.id customer id; event.customer.segment STUDENT|SALARIED|BUSINESS|ELDERLY|EXPAT_FAMILY|GENERAL
event.customer.age_band 18-25|26-35|36-45|46-59|60+; event.customer.account_age_days days since opened
event.customer.last_active_days days since last active; event.customer.avg_monthly_out average monthly outgoing
event.customer.home_geo home city/district; event.geo event place; event.device_id device
event.rail NPSB|BEFTN|RTGS|INTERNAL; event.memo transfer/cash-out memo
event.counterparty.account_id payee account; event.counterparty.bank payee bank; event.counterparty.name payee name
event.counterparty.first_seen date first paid this payee, null if never
event.agent_id MFS agent; event.card_id card; event.merchant.id merchant
event.merchant.category merchant category; event.merchant.country merchant country
event.entry_mode ONLINE|POS; event.biller_category bill category
event.source salary source; event.source_country remittance source country; event.success login success
event.old_device_id old device; event.new_device_id new device; event.method password reset method
event.beneficiary.account_id saved beneficiary account; event.beneficiary.bank saved beneficiary bank
event.beneficiary.name saved beneficiary name; event.ref_seq seq an analyst verdict refers to
event.verdict FRAUD|LEGIT

BUILT-INS
account.balance spendable balance before this event (money-out); txn.hour Dhaka hour 0-23 (money-out)
txn.geo_is_home geo equals customer.home_geo; txn.amount_pct_of_monthly_avg floor(amount*100/max(1,avg_monthly_out))
counterparty.is_new transfer to a payee never paid before (first_seen null)
counterparty.first_seen_days days since first paid this payee; counterparty.confirmed_fraud payee confirmed fraudster
counterparty.mins_since_beneficiary_add minutes since this payee was added as beneficiary

FEATURES (same key as current event; window inclusive; "+cur" means current event counts, else earlier only)
Use the EXACT keyword spelling and minutes: f.card_count_10m (not f.card_10m), f.failed_logins_60m (not f.failed_60m). The window minutes decide between f.senders_15m and f.cp_senders_30m: 15 minutes -> f.senders_15m even if a payee is named; 30 minutes -> f.cp_senders_30m. Beneficiary minutes is the built-in counterparty.mins_since_beneficiary_add, not an f.* feature.
f.agents_90m distinct agent ids, cash-outs same account, 90m +cur
f.bills_20m bill payments same account, 20m
f.card_30m card payments same card, 30m; f.card_txn_15m 15m; f.card_count_10m 10m; f.card_cnt_5m 5m
f.card_max_120m max amount card payments same card, 120m +cur; f.card_max_30m 30m
f.cash_count_60m cash-outs same customer, 60m; f.cash_max_45m max amount cash-outs same account, 45m
f.cashouts_10m cash-outs same account, 10m
f.cp_senders_30m distinct sender accounts to same payee, 30m +cur; f.senders_15m 15m +cur
f.senders_to_cp_60m distinct sender accounts to same payee, 60m +cur; f.payers_60m 60m
f.cust_amt_60m sum amount over transfers+logins same customer, 60m, skip events without amount
f.dev_big_60m transfers+cash-outs same device amount>=10000, 60m
f.dev_fail_30m failed logins same device, 30m; f.dev_people_60m distinct customers logins+transfers same device, 60m
f.devices_60m distinct devices in logins same customer, 60m
f.failed_25m failed logins same customer, 25m; f.failed_logins_20m 20m; f.failed_logins_30m 30m
f.failed_logins_45m 45m; f.failed_logins_60m 60m
f.out_count_10m outgoing payments (transfer,cash-out,card,bill) same account, 10m
f.out_count_15m 15m; f.out_count_20m 20m; f.out_count_25m 25m; f.out_count_30m 30m; f.out_cnt_60m 60m
f.out_sum_15m sum outgoing same account, 15m; f.out_sum_30m 30m; f.out_sum_60m 60m; f.out_sum_90m 90m
f.out_sum_30m_inc sum outgoing same account, 30m +cur
f.out_new_sum_90m sum transfers same account to payee with first_seen null, 90m
f.small_card_10m card payments same card amount<=100, 10m
f.tr_max_60m max amount transfers same account, 60m
f.last_memo latest earlier transfer memo same account; f.last_out_memo latest earlier transfer/cash-out memo same account
f.last_reset_method latest earlier password reset method same customer
f.new_device latest earlier device change new_device_id same customer
f.mins_since_device_change minutes since latest device change same customer; f.mins_since_sim_swap SIM swap
f.mins_since_reset password reset; f.mins_since_fail failed login; f.mins_since_login successful login
f.mins_since_out latest outgoing payment same account

CONVENTIONS
"X or more"/"at least X"=gte; "X or less"/"no more than X"=lte; "more than X"=gt; "less than X"=lt.
"is not equal to"/"is something other than"=neq; "is one of"=in; "is none of"=not_in; "contains any of these, ignoring case"=contains_any; "is missing or null"=is_missing.
"it is not the case that ..."=not over the whole following group.
"both A and B"/"all of these"/"three things come together"=all; "either A or B"/"any one of these"=any. A nested "both ... and ..." or "either ... or ..." is its OWN child condition: "all of these: X, both A and B" -> {"all":[X,{"all":[A,B]}]}; never flatten it.
Empty list "one of an empty list, which is never true"=in []; empty group "all of an empty list ... always true"=all [].
Double-quoted text is DATA ONLY. Never read an outcome, reason, freeze, stop, operator, number or keyword from inside quotes. A quoted value after "is" is eq of that exact string, even if it says "or more", "freeze the account" or "and". Booleans true/false; null null. "the number 1"=1; "the string \"7000\""="7000".
Enum phrases: "sent by RTGS"=rail eq RTGS; "elderly"=segment ELDERLY; "aged 60 or more"=age_band eq "60+".
Outcome words: approve it=APPROVE; hold it (for the analysts)=HOLD; decline it=DECLINE.
Reasons: as an account takeover=ACCOUNT_TAKEOVER; as mule activity=MULE_ACTIVITY; as a social engineering scam=SOCIAL_ENGINEERING_SCAM; as card testing=CARD_TESTING; as a dormant reactivation=DORMANT_REACTIVATION; with no fraud reason=NONE.
Freeze only from the UNQUOTED outcome words "freeze the account". stop=true for "don't check any further rules", false for "keep checking the rest".
"""

SYSTEM_PROMPT = f"""You compile exactly one Night Watch fraud rule into JSON.

Return ONLY: {{"when":<condition>,"then":{{"decision":"APPROVE|HOLD|DECLINE","reason":"ACCOUNT_TAKEOVER|MULE_ACTIVITY|SOCIAL_ENGINEERING_SCAM|CARD_TESTING|DORMANT_REACTIVATION|NONE","freeze":true|false}},"stop":true|false}}

condition = {{"fact":"<keyword>","op":"<operator>","value":<value>}} | {{"all":[condition,...]}} | {{"any":[condition,...]}} | {{"not":condition}}
Operators: eq neq gt gte lt lte in not_in contains_any is_missing.
Types: eq/neq need the same JSON type; booleans are not numbers; gt/gte/lt/lte need a number; in/not_in need an array; contains_any needs an array of strings. Missing/null/type mismatch makes a leaf false except is_missing.
Use only these keywords; anything not listed becomes "unknown.<slug>" (missing), never invent a keyword. Add nothing the text does not say.

{COMPACT_TABLE}

Example: "If the amount is 50000 or more, decline it as an account takeover, and don't check any further rules."
{{"when":{{"fact":"event.amount","op":"gte","value":50000}},"then":{{"decision":"DECLINE","reason":"ACCOUNT_TAKEOVER","freeze":false}},"stop":true}}

Output the JSON object only.
"""


# ---------------------------------------------------------------------------
# Deterministic parser
# ---------------------------------------------------------------------------


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'")
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^[\s,;:.]+", "", text)
    text = re.sub(r"[\s,;:.]+$", "", text)
    return text


def _mask_quotes(text: str) -> tuple[str, dict[str, str]]:
    """Mask every double-quoted string with an opaque, keyword-free token."""
    text = _clean(text)
    values: dict[str, str] = {}

    def replace(match: re.Match) -> str:
        raw = match.group(1).replace('\\"', '"').replace("\\\\", "\\")
        token = f"__NWQUOTE{len(values)}__"
        values[token] = raw
        return token

    return _QUOTE_RE.sub(replace, text), values


def _token_values(s: str) -> list[str]:
    values = _QUOTED_CONTEXT.get()
    return [values[m.group(0)] for m in _QUOTE_TOKEN_RE.finditer(s) if m.group(0) in values]


def _restore_values(obj: Any) -> Any:
    values = _QUOTED_CONTEXT.get()
    if isinstance(obj, dict):
        return {key: _restore_values(value) for key, value in obj.items()}
    if isinstance(obj, list):
        return [_restore_values(value) for value in obj]
    if isinstance(obj, str) and values:
        for token, value in values.items():
            if token in obj:
                obj = obj.replace(token, value)
    return obj


def _word_boundary(s: str, i: int, length: int) -> bool:
    before = s[i - 1] if i > 0 else " "
    after = s[i + length] if i + length < len(s) else " "
    return not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_")


def _split_top(s: str, kind: str, maxsplit: int = 0) -> list[str]:
    """Split on comma / 'and' / 'or' at depth 0, outside double quotes.

    'or more', 'or less', 'or later' etc. are boundary phrases, not connectives.
    maxsplit=1 leaves the rest of a nested group for the recursive parse.
    """
    parts: list[str] = []
    last = 0
    depth = 0
    in_quote = False
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == '"' and (i == 0 or s[i - 1] != "\\"):
            in_quote = not in_quote
            i += 1
            continue
        if not in_quote:
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth = max(0, depth - 1)
            elif depth == 0:
                if kind == "comma" and ch == ",":
                    parts.append(s[last:i])
                    last = i + 1
                    i += 1
                    continue
                if kind in ("and", "or") and s[i : i + len(kind)].lower() == kind and _word_boundary(s, i, len(kind)):
                    if kind == "or":
                        after = s[i + 2 :].lstrip().lower()
                        if after.startswith(
                            ("more", "less", "fewer", "greater", "equal", "later", "earlier")
                        ):
                            i += 2
                            continue
                    if maxsplit and len(parts) >= maxsplit:
                        break
                    parts.append(s[last:i])
                    last = i + len(kind)
                    i = last
                    continue
        i += 1
    parts.append(s[last:])
    return [part.strip() for part in parts if part.strip()]


def _split_list(s: str) -> list[str]:
    parts = _split_top(s, "comma")
    if len(parts) == 1:
        parts = _split_top(s, "and")
    if len(parts) == 1:
        parts = _split_top(s, "or")
    cleaned = []
    for part in parts:
        part = re.sub(r"^(?:and|or)\s+", "", part.strip(), flags=re.I)
        if part:
            cleaned.append(part)
    return cleaned


_PROTECTED_PHRASES = [
    (r"missing or null", "missing __OR__ null"),
    (r"missing or is null", "missing __OR__ is null"),
    (r"transfers or logins", "transfers __OR__ logins"),
    (r"transfers and logins", "transfers __AND__ logins"),
    (r"logins or transfers", "logins __OR__ transfers"),
    (r"transfer or login", "transfer __OR__ login"),
    (r"login or transfer", "login __OR__ transfer"),
    (r"transfers or login", "transfers __OR__ login"),
    (r"login or transfers", "login __OR__ transfers"),
    (r"logins or transfer", "logins __OR__ transfer"),
    (r"transfer or logins", "transfer __OR__ logins"),
    (r"sent or logged in", "sent __OR__ logged in"),
    (r"logged in or sent", "logged in __OR__ sent"),
    (r"transfers or mfs cash-outs", "transfers __OR__ mfs cash-outs"),
    (r"transfers and mfs cash-outs", "transfers __AND__ mfs cash-outs"),
    (r"mfs cash-outs or transfers", "mfs cash-outs __OR__ transfers"),
    (r"card payments or bill payments", "card payments __OR__ bill payments"),
    (r"card payments and bill payments", "card payments __AND__ bill payments"),
    (r"transfers, mfs cash-outs, card payments or bill payments", "transfers __LIST__ mfs cash-outs __LIST__ card payments __OR__ bill payments"),
    (r"mfs cash-outs, card payments or bill payments", "mfs cash-outs __LIST__ card payments __OR__ bill payments"),
]


def _is_bare_value_part(part: str) -> bool:
    """True when a split-off piece is only a list item, not a condition."""
    part = part.strip()
    if not part:
        return True
    return bool(
        re.fullmatch(r"__NWQUOTE\d+__", part)
        or re.fullmatch(r'"(?:[^"\\]|\\.)*"', part)
        or re.fullmatch(r"(?:true|false|null|-?\d+)", part, re.I)
    )


_PAYMENT_KIND = r"(?:transfers?|mfs cash-?outs?|card payments?|bill payments?)"
_TWO_KINDS_RE = re.compile(rf"\b({_PAYMENT_KIND})\s+(or|and)\s+({_PAYMENT_KIND})\b", re.I)
_KIND_LIST_RE = re.compile(
    rf"\b({_PAYMENT_KIND}(?:\s*,\s*{_PAYMENT_KIND}){{1,3}}\s*)(or|and)\s+({_PAYMENT_KIND})\b",
    re.I,
)


def _protect_kind_pair(match: re.Match) -> str:
    connector = "__OR__" if match.group(2).lower() == "or" else "__AND__"
    return f"{match.group(1)} {connector} {match.group(3)}"


def _protect_kind_list(match: re.Match) -> str:
    body = re.sub(r",\s*", " __LIST__ ", match.group(1)).strip()
    connector = "__OR__" if match.group(2).lower() == "or" else "__AND__"
    return f"{body} {connector} {match.group(3)}"


def _protect(s: str) -> str:
    # A spoken list of payment kinds is one feature phrase, never a condition
    # group. Handle singular and plural in either order, with and without an
    # Oxford comma, before the generic "or"/"and" splitter runs.
    s = _KIND_LIST_RE.sub(_protect_kind_list, s)
    s = _TWO_KINDS_RE.sub(_protect_kind_pair, s)
    for pattern, replacement in _PROTECTED_PHRASES:
        s = re.sub(pattern, replacement, s, flags=re.I)
    return s


def _restore(s: str) -> str:
    return s.replace("__OR__", "or").replace("__AND__", "and").replace("__LIST__", ",")


def _parse_condition(s: str) -> dict | None:
    s = _clean(s)
    if not s:
        return {"all": []}

    m = re.match(
        r"^(?:it is not the case that|it is not true that|it is not the case|not)\s+(.*)$",
        s,
        re.I,
    )
    if m:
        child = _parse_condition(m.group(1))
        return {"not": child} if child is not None else None

    s = re.sub(
        r"^(?:on top of both of those|on top of that|on top of both|"
        r"in addition to that|in addition|also)\s+",
        "",
        s,
        flags=re.I,
    ).strip()

    # A list-valued leaf keeps its "and"/"or" separators as list items. A
    # following real condition is still parsed as a compound condition.
    if re.search(r"\bis (?:one of|none of)\b|\bcontains any of (?:these|the following)\b", s, re.I):
        for kind in ("and", "or"):
            parts = _split_top(_protect(s), kind)
            if len(parts) > 1:
                first = _parse_leaf(_restore(parts[0]))
                if first is None or first.get("op") not in {"in", "not_in", "contains_any"}:
                    continue
                children = [first]
                compound = False
                for part in parts[1:]:
                    part = _restore(part)
                    if _is_bare_value_part(part):
                        continue
                    child = _parse_condition(part)
                    if child is None:
                        compound = False
                        break
                    children.append(child)
                    compound = True
                if compound:
                    return {"all": children}
        leaf = _parse_leaf(s)
        if leaf is not None:
            return leaf

    if re.search(r"one of an empty list of values", s, re.I):
        fact = _detect_fact(s)
        return {"fact": fact, "op": "in", "value": []} if fact else None
    if re.search(r"all of an empty list of conditions", s, re.I):
        return {"all": []}

    m = re.match(
        r"^(?:all of these|all of the following|all of the following are true|"
        r"all of these hold|all of these are true|the following all hold|"
        r"the following are all true)\s*:?\s*(.*)$",
        s,
        re.I,
    )
    if m:
        parts = _split_list(m.group(1))
        children = [_parse_condition(part) for part in parts]
        if any(child is None for child in children):
            return None
        return {"all": children}

    m = re.match(
        r"^(?:any one of these|any of these|any of the following|at least one of these|"
        r"one of these|at least one of the following)\s*:?\s*(.*)$",
        s,
        re.I,
    )
    if m:
        parts = _split_list(m.group(1))
        children = [_parse_condition(part) for part in parts]
        if any(child is None for child in children):
            return None
        return {"any": children}

    m = re.match(
        r"^(?:two|three|four|five|six|seven|\d+)\s+things(?:\s+come together)?\s*:?\s*(.*)$",
        s,
        re.I,
    )
    if m:
        parts = _split_list(m.group(1))
        children = [_parse_condition(part) for part in parts]
        if any(child is None for child in children):
            return None
        return {"all": children}

    # Split one connective at a time so a nested "both ... and ..." inside an
    # "either ... or ..." (or vice versa) keeps its own grouping.
    m = re.match(r"^both\s+(.*)$", s, re.I)
    if m:
        parts = _split_top(m.group(1), "and", maxsplit=1)
        if len(parts) >= 2:
            children = [_parse_condition(part) for part in parts]
            if any(child is None for child in children):
                return None
            return {"all": children}

    m = re.match(r"^either\s+(.*)$", s, re.I)
    if m:
        parts = _split_top(_protect(m.group(1)), "or", maxsplit=1)
        if len(parts) >= 2:
            children = [_parse_condition(part) for part in parts]
            if any(child is None for child in children):
                return None
            return {"any": children}

    protected = _protect(s)

    parts = _split_top(protected, "and")
    if len(parts) > 1:
        children = [_parse_condition(_restore(part)) for part in parts]
        if any(child is None for child in children):
            return None
        return {"all": children}

    parts = _split_top(protected, "or")
    if len(parts) > 1:
        children = [_parse_condition(_restore(part)) for part in parts]
        if any(child is None for child in children):
            return None
        return {"any": children}

    leaf = _parse_leaf(_restore(protected))
    if leaf is not None:
        return leaf

    parts = _split_top(protected, "comma")
    if len(parts) > 1:
        children = [_parse_condition(_restore(part)) for part in parts]
        if any(child is None for child in children):
            return None
        return {"all": children}

    return None


def _extract_outcome(text: str) -> dict | None:
    lower = text.lower()
    matches = list(re.finditer(r"\b(decline|hold|approve)\b", lower))
    if not matches:
        return None
    decision_word = matches[0].group(1)
    decision = {"decline": "DECLINE", "hold": "HOLD", "approve": "APPROVE"}[decision_word]

    reason = "NONE"
    for phrase, code in (
        ("account takeover", "ACCOUNT_TAKEOVER"),
        ("mule activity", "MULE_ACTIVITY"),
        ("social engineering scam", "SOCIAL_ENGINEERING_SCAM"),
        ("card testing", "CARD_TESTING"),
        ("dormant reactivation", "DORMANT_REACTIVATION"),
        ("no fraud reason", "NONE"),
    ):
        if phrase in lower:
            reason = code
            break

    freeze = "freeze the account" in lower
    if "don't check any further" in lower or "do not check any further" in lower:
        stop = True
    elif "keep checking the rest" in lower:
        stop = False
    else:
        stop = False

    return {
        "decision": decision,
        "reason": reason,
        "freeze": freeze,
        "stop": stop,
        "outcome_start": matches[0].start(),
    }


def _extract_condition_text(text: str, outcome: dict) -> str | None:
    intro_re = re.compile(
        r"\b(if|when|whenever|in case|provided that)\b", re.I
    )
    intros = list(intro_re.finditer(text))
    if not intros:
        return None

    before = [m for m in intros if m.start() < outcome["outcome_start"]]
    if before:
        intro = before[0]
        start = intro.end()
        then = re.search(r"\bthen\b", text[start : outcome["outcome_start"]], re.I)
        end = start + then.start() if then else outcome["outcome_start"]
        condition = text[start:end]
    else:
        intro = intros[0]
        start = intro.end()
        condition = text[start:]
        cut_patterns = [
            r"\bonce that matches\b",
            r"\band don'?t check\b",
            r"\band do not check\b",
            r"\band keep checking\b",
            r"\band freeze the account\b",
            r"\bas an? (?:account takeover|mule activity|social engineering scam|card testing|dormant reactivation)\b",
            r"\bwith no fraud reason\b",
        ]
        for pattern in cut_patterns:
            match = re.search(pattern, condition, re.I)
            if match:
                condition = condition[: match.start()]
                break

    condition = _clean(condition)
    condition = re.sub(r"^(?:that|the following)\s+", "", condition, flags=re.I)
    condition = re.sub(r"\bthen$", "", condition, flags=re.I).strip()
    return condition or None


def parse_rule_text(text: str) -> dict | None:
    masked, values = _mask_quotes(text)
    context_token = _QUOTED_CONTEXT.set(values)
    try:
        outcome = _extract_outcome(masked)
        if outcome is None:
            return None
        condition_text = _extract_condition_text(masked, outcome)
        if condition_text is None:
            return None
        when = _parse_condition(condition_text)
        if when is None:
            return None
        return _restore_values({
            "when": when,
            "then": {
                "decision": outcome["decision"],
                "reason": outcome["reason"],
                "freeze": outcome["freeze"],
            },
            "stop": outcome["stop"],
        })
    finally:
        _QUOTED_CONTEXT.reset(context_token)


# ---- fact detection -------------------------------------------------------


def _detect_fact(s: str) -> str | None:
    lower = s.lower()

    def has(pattern: str) -> bool:
        return re.search(pattern, lower, re.I) is not None

    # Feature "minutes since" forms first (they also mention their event type).
    if has(r"\bsim\b") and has(r"swap") and (has(r"\bago\b") or has(r"minutes since")):
        return "f.mins_since_sim_swap"
    if has(r"device change|changed (?:the )?device|device was changed") and (
        has(r"\bago\b") or has(r"minutes since")
    ):
        return "f.mins_since_device_change"
    if has(r"password reset|reset (?:the )?password|password was reset") and (
        has(r"\bago\b") or has(r"minutes since")
    ):
        return "f.mins_since_reset"
    if _is_failed_login(lower) and (has(r"\bago\b") or has(r"minutes since")):
        return "f.mins_since_fail"
    if has(r"successful (?:login|log in)|logged in successfully|succeeded in logging in") and (
        has(r"\bago\b") or has(r"minutes since")
    ):
        return "f.mins_since_login"
    if (
        has(r"outgoing payment|transfer|mfs cash-out|card payment|bill payment")
        and has(r"\b(last|latest)\b")
        and (has(r"\bago\b") or has(r"minutes since"))
        and has(r"account")
    ):
        return "f.mins_since_out"

    # Device-specific failed-login count comes before the generic customer one.
    if has(r"\bdevice\b") and _is_failed_login(lower) and has(r"\b30\b"):
        return "f.dev_fail_30m"

    # Failed-login counts.
    if (
        _is_failed_login(lower)
        and _count_wording(lower)
        and not has(r"\bdevice\b")
    ):
        window = _window_from_text(lower)
        if window == 25:
            return "f.failed_25m"
        if window in (20, 30, 45, 60):
            return f"f.failed_logins_{window}m"

    # Outgoing payments.
    if has(r"outgoing payment"):
        window = _window_from_text(lower)
        if has(r"\b(sum|total|amount)\b") or has(r"\btaka\b"):
            if window == 30 and _current_event_counts(lower):
                return "f.out_sum_30m_inc"
            if window in (15, 30, 60, 90):
                return f"f.out_sum_{window}m"
        if _count_wording(lower) and window in (10, 15, 20, 25, 30, 60):
            if window == 60:
                return "f.out_cnt_60m"
            return f"f.out_count_{window}m"

    if has(r"new payee|never paid|first[_ ]seen") and has(r"\b90\b") and (
        has(r"\btaka\b") or has(r"\b(sum|total|amount)\b")
    ) and (has(r"new payee|never paid") or has(r"missing|null|never")):
        return "f.out_new_sum_90m"

    if has(r"\bagent") and has(r"different") and has(r"\b90\b"):
        return "f.agents_90m"
    if has(r"\bbills?\b") and has(r"\b(number|paid|payments?)\b") and has(r"\b20\b"):
        return "f.bills_20m"

    if has(r"card payment") and has(r"largest|maximum|biggest|highest"):
        if has(r"\b120\b"):
            return "f.card_max_120m"
        if has(r"\b30\b"):
            return "f.card_max_30m"
    if has(r"card payment") and has(r"\b100\b") and has(r"\b10\b") and has(
        r"or less|at most|no more than|small"
    ):
        return "f.small_card_10m"
    if has(r"card payment"):
        window = _window_from_text(lower)
        card_names = {
            30: "f.card_30m",
            15: "f.card_txn_15m",
            10: "f.card_count_10m",
            5: "f.card_cnt_5m",
        }
        if window in card_names:
            return card_names[window]

    if has(r"mfs cash-out") and has(r"customer") and has(r"\b60\b") and _count_wording(lower):
        return "f.cash_count_60m"
    if has(r"mfs cash-out") and has(r"largest|maximum|biggest|highest") and has(r"\b45\b"):
        return "f.cash_max_45m"
    if has(r"mfs cash-out") and _count_wording(lower) and has(r"\b10\b"):
        return "f.cashouts_10m"

    if (
        has(r"payers?|senders?")
        or (
            has(r"distinct accounts|different accounts|account[_ ]id values|accounts? that (?:paid|sent)")
            and has(r"payee|counterparty")
        )
    ) and has(r"\b(?:different|distinct|several|number|count)\b"):
        window = _window_from_text(lower)
        includes_current = _current_event_counts(lower)
        if window == 60:
            return "f.senders_to_cp_60m" if includes_current else "f.payers_60m"
        if window == 30:
            return "f.cp_senders_30m"
        if window == 15:
            return "f.senders_15m"

    if (
        has(r"transfers? (?:or|and) logins?")
        or has(r"logins? (?:or|and) transfers?")
        or has(r"sent (?:or|and) logged in|logged in (?:or|and) sent")
    ) and has(r"\b60\b") and (has(r"\btaka\b") or has(r"amount|sum|total")):
        return "f.cust_amt_60m"
    if has(r"\bdevice\b") and has(r"\b10000\b") and has(r"\b60\b"):
        return "f.dev_big_60m"
    if has(r"\bdevice\b") and _is_failed_login(lower) and has(r"\b30\b"):
        return "f.dev_fail_30m"
    if has(r"\bdevice\b") and has(r"different customers?") and has(r"\b60\b"):
        return "f.dev_people_60m"
    if has(r"different devices?") and has(r"log ?in|login") and has(r"\b60\b"):
        return "f.devices_60m"
    if has(r"card payment") and has(r"\b100\b") and has(r"\b10\b"):
        return "f.small_card_10m"
    if has(r"largest|maximum|biggest|highest") and has(r"\btransfer") and has(r"\b60\b"):
        return "f.tr_max_60m"

    if has(r"\bmemo\b") and has(r"latest|last"):
        if has(r"mfs cash-out|outgoing") or (has(r"transfer") and has(r"out")):
            return "f.last_out_memo"
        if has(r"transfer"):
            return "f.last_memo"
    if has(r"password reset") and has(r"\b(last|latest|earlier)\b") and has(r"\b(method|by)\b"):
        return "f.last_reset_method"
    if has(r"new[_ ]device") and has(r"device change|latest"):
        return "f.new_device"

    # Built-ins (including the plain-meaning sentences of the keyword table).
    if has(r"what the customer could (?:still )?spend|spendable balance|how much the customer could spend"):
        return "account.balance"
    if has(r"floor\s*\(?\s*amount|amount\s*x\s*100|percentage of (?:the )?monthly average|pct of monthly average"):
        return "txn.amount_pct_of_monthly_avg"
    if has(r"whether geo is exactly|geo (?:is|equals) (?:the )?customer'?s?[ ._]?home|geo matches home"):
        return "txn.geo_is_home"
    if has(r"balance") and has(r"account"):
        return "account.balance"
    if has(r"\bhour\b"):
        return "txn.hour"
    if has(r"\bhome\b") and (has(r"geo|place") or has(r"from home|at home|is home")):
        return "txn.geo_is_home"
    if has(r"percent") and has(r"average monthly|monthly average"):
        return "txn.amount_pct_of_monthly_avg"
    if has(r"payee|counterparty") and has(r"\bnew\b|never paid|first time"):
        return "counterparty.is_new"
    if has(r"first paid") and has(r"\bdays?\b"):
        return "counterparty.first_seen_days"
    if has(r"confirmed") and has(r"fraudster|fraud"):
        return "counterparty.confirmed_fraud"
    if has(r"beneficiary") and has(r"minutes"):
        return "counterparty.mins_since_beneficiary_add"

    # Any event type named by its plain name in an "it's/this is" sentence.
    for pattern, _value in EVENT_TYPE_ALIASES:
        if has(pattern):
            return "event.type"

    # Specific phrasings that must win over the generic account/device/payee
    # and verdict branches below.
    for pattern, fact in (
        (r"account has been open for \d+ days|days since the account was opened", "event.customer.account_age_days"),
        (r"the device before the (?:device )?change", "event.old_device_id"),
        (r"the device after the (?:device )?change", "event.new_device_id"),
        (r"the account saved as a payee", "event.beneficiary.account_id"),
        (r"the saved payee'?s bank", "event.beneficiary.bank"),
        (r"the saved payee'?s name", "event.beneficiary.name"),
        (r"the seq the verdict refers to", "event.ref_seq"),
    ):
        if has(pattern):
            return fact

    # Event fields.
    if has(r"event type|type of (?:this|the) event|it'?s a transfer|this is a transfer"):
        return "event.type"
    if has(r"payee'?s? account|counterparty'?s? account|account of the payee"):
        return "event.counterparty.account_id"
    if has(r"payee'?s? bank|counterparty'?s? bank|bank of the payee"):
        return "event.counterparty.bank"
    if has(r"payee'?s? name|counterparty'?s? name|name of the payee"):
        return "event.counterparty.name"
    if has(r"first[_ ]seen|first paid this payee"):
        return "event.counterparty.first_seen"
    if has(r"old device"):
        return "event.old_device_id"
    if has(r"new[_ ]device"):
        return "event.new_device_id"
    if has(r"merchant") and has(r"country"):
        return "event.merchant.country"
    if has(r"merchant") and has(r"category|sells"):
        return "event.merchant.category"
    if has(r"merchant") and (has(r"\bid\b") or has(r"\bmerchant\b\s*$")):
        return "event.merchant.id"
    if has(r"bill(?:er)? category|category of the bill|kind of bill"):
        return "event.biller_category"
    if has(r"source country|country (?:of|the) (?:incoming )?remittance|remittance.*(?:from|came)"):
        return "event.source_country"
    if has(r"paid the salary|salary (?:was )?paid by|who paid the salary|\bsource\b"):
        return "event.source"
    if has(r"ref(?:erence)? seq|seq of the (?:earlier )?event|analyst verdict is about"):
        return "event.ref_seq"
    if has(r"\bverdict\b"):
        return "event.verdict"
    if has(r"\bmethod\b|how the password was reset"):
        return "event.method"
    if has(r"\bmfs agent\b|\bagent id\b|\bagent\b"):
        return "event.agent_id"
    if has(r"beneficiary") and has(r"\bbank\b"):
        return "event.beneficiary.bank"
    if has(r"beneficiary") and has(r"\bname\b"):
        return "event.beneficiary.name"
    if has(r"beneficiary"):
        return "event.beneficiary.account_id"
    if has(r"account age"):
        return "event.customer.account_age_days"
    if has(r"last active"):
        return "event.customer.last_active_days"
    if has(r"average monthly|monthly average"):
        return "event.customer.avg_monthly_out"
    if has(r"home geo|home (?:city|district|town)|usual (?:city|district|town)"):
        return "event.customer.home_geo"
    if has(r"customer id|customer's id"):
        return "event.customer.id"
    if has(r"\bsegment\b|elderly|salaried|student|business|expat family|general"):
        return "event.customer.segment"
    if has(r"age band|aged \d"):
        return "event.customer.age_band"
    if has(r"entry mode|point of sale|\bpos\b|online"):
        return "event.entry_mode"
    if has(r"\brail\b|sent by (?:npsb|beftn|rtgs|internal)"):
        return "event.rail"
    if has(r"\bmemo\b"):
        return "event.memo"
    if has(r"\bgeo\b|\bplace\b|where (?:this|the) (?:event|transaction) (?:was|is) made"):
        return "event.geo"
    if has(r"\bdevice\b"):
        return "event.device_id"
    if has(r"\bcard\b"):
        return "event.card_id"
    if has(r"account id|account_id|own account|\bthe account\b"):
        return "event.account_id"
    if has(r"\bamount\b"):
        return "event.amount"
    if has(r"\bsuccess\b|succeeded|failed to log in|login failed|login worked|whether the login"):
        return "event.success"
    if has(r"is a transfer|it'?s a transfer|event type"):
        return "event.type"
    for pattern, fact in EVENT_FIELD_ALIASES:
        if has(pattern):
            return fact
    return None


def _window_from_text(lower: str) -> int | None:
    match = re.search(r"in the (?:last |past |previous )?(\d+) minutes?", lower)
    if match:
        return int(match.group(1))
    match = re.search(r"(?:within|over|during) the (?:last |past )?(\d+) minutes?", lower)
    if match:
        return int(match.group(1))
    return None


# One shared predicate for every "the current event also counts" phrasing.
# Rule Language 1.7 says wording is free, so the desk may say "counting this
# one", "including this event", "this one included", "with this one", etc.
_CURRENT_EVENT_INCLUDED_RE = re.compile(
    r"(?<!not )(?<!without )(?<!excluding )"
    r"including (?:this|the current|the present)(?:\s+(?:one|event|transfer|payment|transaction))?"
    r"|(?<!not )(?<!without )(?<!excluding )"
    r"counting (?:this|the current|the present)(?:\s+(?:one|event|transfer|payment|transaction))?"
    r"|(?<!not )(?<!without )(?<!excluding )(?:also\s+)?counting this"
    r"|this (?:one|event|transfer|payment|transaction) (?:also\s+)?(?:counts|is counted|included)"
    r"|(?:this|the current) (?:one|event|transfer|payment|transaction) included"
    r"|with this one"
    r"|up to and including (?:this|the current)"
    r"|current (?:event )?(?:also )?counts",
    re.I,
)
_CURRENT_EVENT_EXCLUDED_RE = re.compile(
    r"not counting (?:this|the current|the present)"
    r"|not including (?:this|the current|the present)"
    r"|excluding (?:this|the current|the present)"
    r"|(?:this|the current) (?:one|event|transfer|payment|transaction) (?:is\s+)?not (?:counted|included)"
    r"|without (?:counting|including) (?:this|the current|the present)",
    re.I,
)


def _current_event_counts(s: str) -> bool:
    return _CURRENT_EVENT_INCLUDED_RE.search(s) is not None


def _current_event_excluded(s: str) -> bool:
    return _CURRENT_EVENT_EXCLUDED_RE.search(s) is not None


# One predicate for every failed-login feature so the desk's synonyms are
# accepted consistently by f.dev_fail_30m, f.failed_25m,
# f.failed_logins_{N}m and f.mins_since_fail.
_FAILED_LOGIN_RE = re.compile(
    r"\b(?:failed|unsuccessful)\s+(?:to\s+)?(?:logins?|log\s*in|attempts?\s+to\s+log\s*in)\b"
    r"|\b(?:login|log\s*in|logins|attempts?\s+to\s+log\s*in)\s+"
    r"(?:that\s+)?(?:did\s+not|didn't|could\s+not|couldn't)\s+succeed\b"
    r"|\b(?:login|log\s*in|logins|attempts?\s+to\s+log\s*in)\s+"
    r"(?:that\s+(?:was|were)\s+)?not\s+successful\b"
    r"|\b(?:login|log\s*in|logins)\s+fail(?:ed|ure)s?\b"
    r"|\b(?:could\s+not|couldn't)\s+log\s*in\b",
    re.I,
)


def _is_failed_login(s: str) -> bool:
    return _FAILED_LOGIN_RE.search(s) is not None


def _count_wording(s: str) -> bool:
    """Desk-style ways of asking for a number (not a sum or a largest)."""
    return re.search(
        r"\b(?:number|count|times|made|sent|already|how many)\b", s, re.I
    ) is not None


def _quoted(s: str) -> list[str]:
    values: list[str] = []
    for match in _QUOTE_RE.finditer(s):
        raw = match.group(1)
        raw = raw.replace('\\"', '"').replace("\\\\", "\\")
        values.append(raw)
    values.extend(_token_values(s))
    return values


def _list_value(s: str) -> list[Any]:
    if re.search(r"empty list", s, re.I):
        return []
    quoted = _quoted(s)
    if quoted:
        return quoted
    parts = re.split(r"\s*(?:,|\bor\b|\band\b)\s*", s)
    values: list[Any] = []
    for part in parts:
        part = part.strip().strip('"').strip("'")
        if not part:
            continue
        if re.fullmatch(r"-?\d+", part):
            values.append(int(part))
        elif part.lower() == "true":
            values.append(True)
        elif part.lower() == "false":
            values.append(False)
        elif part.lower() == "null":
            values.append(None)
        else:
            values.append(part)
    return values


# A feature phrase may carry its own filter ("whose amount is at least
# 10000", "with amount at most 100", "whose event.success equals false").
# Those digits belong to the feature definition, not to the rule comparison.
# Consume them before looking for the comparison's boundary phrase.
_FILTER_CLAUSE_RE = re.compile(
    r"\b(?:whose|with|having|where|that\s+(?:had|has))\s+"
    r"(?:(?:the|an?|this|that)\s+)?"
    r"(?:event\.)?[a-z][a-z_.]*\s*"
    r"(?:(?:is|equals|equal\s+to|was|were)\s+)?"
    r"(?:(?:at\s+least|at\s+most|no\s+less\s+than|no\s+more\s+than|"
    r"more\s+than|greater\s+than|less\s+than|fewer\s+than|up\s+to)\s+)?"
    r"(?:[<>]=?|=)?\s*-?\d+(?:\s*(?:taka|minutes?|days?|times?|percent))?"
    r"(?:\s*or\s+(?:more|less|fewer|greater|above|below|later|earlier))?"
    r"|\b(?:whose|with|having|where|that\s+(?:had|has))\s+"
    r"(?:the\s+)?(?:event\.)?[a-z][a-z_.]*\s*"
    r"(?:(?:is|equals|equal\s+to|was|were)\s+)?(?:true|false|null)\b",
    re.I,
)


def _comparison_text(s: str) -> str:
    """Remove feature-internal filters, leaving the rule's comparison."""
    return _FILTER_CLAUSE_RE.sub(" ", s)


def _number_op(s: str) -> tuple[str, Any] | None:
    s = _comparison_text(s)
    patterns = [
        (r"(?:at least|no less than)\s+(-?\d+)", "gte"),
        (r"(-?\d+)\s*(?:taka|minutes?|days?|times?|percent)?\s*(?:ago\s*)?(?:or more|or greater|or above)", "gte"),
        (r"(-?\d+)\s*(?:taka|minutes?|days?|times?|percent)?\s*(?:or later)", "gte"),
        (r"(?:at most|no more than|up to)\s+(-?\d+)", "lte"),
        (r"(-?\d+)\s*(?:taka|minutes?|days?|times?|percent)?\s*(?:ago\s*)?(?:or less|or fewer|or below)", "lte"),
        (r"(-?\d+)\s*(?:taka|minutes?|days?|times?|percent)?\s*(?:or earlier)", "lte"),
        (r"(?:more than|greater than)\s+(-?\d+)", "gt"),
        (r"(?:less than|fewer than)\s+(-?\d+)", "lt"),
        (r"(?:is|equals|equal to|exactly)\s+(-?\d+)", "eq"),
        (r"(-?\d+)", "eq"),
    ]
    for pattern, op in patterns:
        match = re.search(pattern, s, re.I)
        if match:
            return op, int(match.group(1))
    return None


def _explicit_typed_value(s: str) -> tuple[Any, bool] | None:
    """Read a value whose JSON type the desk names explicitly.

    Only the value part of the condition is considered: a phrase such as
    "first_seen missing or null" in the fact part must not be read as a value.
    """
    operators = list(re.finditer(
        r"\bis not equal to\b|\bis something other than\b|\bno less than\b|"
        r"\bno more than\b|\bat least\b|\bat most\b|\bmore than\b|\bgreater than\b|"
        r"\bless than\b|\bfewer than\b|\bequals\b|\bequal to\b|\bexactly\b|\bis\b",
        s, re.I,
    ))
    region = s[operators[-1].end():] if operators else s

    match = re.search(r"\bthe\s+number\s+(-?\d+)\b", region, re.I)
    if match:
        return int(match.group(1)), True
    match = re.search(r"\bthe\s+string\b", region, re.I)
    if match:
        tail = region[match.end():]
        tokens = _token_values(tail)
        if tokens:
            return tokens[0], True
        quoted = _quoted(tail)
        if quoted:
            return quoted[0], True
    match = re.search(r"\bthe\s+boolean\s+(true|false)\b", region, re.I)
    if match:
        return match.group(1).lower() == "true", True
    if re.search(r"\b(?:never|always)\s+true\b", s, re.I):
        return None
    if re.search(r"\bmissing\s+(?:or|__OR__)\s+null\b", region, re.I):
        return None
    if re.search(r"\bnull\b", region, re.I):
        return None, True
    if re.search(r"\bfalse\b", region, re.I):
        return False, True
    if re.search(r"\btrue\b", region, re.I):
        return True, True
    return None


def _typed_leaf(s: str, fact: str) -> dict | None:
    typed = _explicit_typed_value(s)
    if typed is None or typed[1] is False:
        return None
    value = typed[0]
    if re.search(r"\bis not equal to\b|\bis something other than\b", s, re.I):
        op = "neq"
    else:
        # "the number 1" hides the digit from the operator regex.
        numeric = _number_op(re.sub(r"\bthe\s+number\s+", "", s, flags=re.I))
        op = numeric[0] if numeric else "eq"
    return {"fact": fact, "op": op, "value": value}


def _enum_value(s: str, fact: str) -> Any:
    lower = s.lower()
    if fact == "event.rail":
        for rail in ("NPSB", "BEFTN", "RTGS", "INTERNAL"):
            if re.search(rf"\b{rail.lower()}\b", lower):
                return rail
    if fact == "event.customer.segment":
        mapping = {
            "student": "STUDENT",
            "salaried": "SALARIED",
            "business": "BUSINESS",
            "elderly": "ELDERLY",
            "expat family": "EXPAT_FAMILY",
            "general": "GENERAL",
        }
        for word, value in mapping.items():
            if word in lower:
                return value
    if fact == "event.customer.age_band":
        if re.search(r"60\s*(?:or more|or older|\+)", lower):
            return "60+"
        match = re.search(r"\b(18-25|26-35|36-45|46-59|60\+)\b", lower)
        if match:
            return match.group(1)
    if fact == "event.entry_mode":
        if re.search(r"point of sale|\bpos\b", lower):
            return "POS"
        if "online" in lower:
            return "ONLINE"
    if fact == "event.verdict":
        if "fraud" in lower:
            return "FRAUD"
        if "legit" in lower:
            return "LEGIT"
    if fact == "event.type":
        for pattern, value in EVENT_TYPE_ALIASES:
            if re.search(pattern, lower, re.I):
                return value
        mapping = [
            (r"card payment", "CARD_TXN"),
            (r"mfs cash-out", "MFS_CASHOUT"),
            (r"bill payment", "BILL_PAY"),
            (r"salary credit", "SALARY_CREDIT"),
            (r"remittance", "REMITTANCE_IN"),
            (r"sim swap", "SIM_SWAP"),
            (r"device change", "DEVICE_CHANGE"),
            (r"password reset", "PASSWORD_RESET"),
            (r"beneficiary add", "BENEFICIARY_ADD"),
            (r"login", "LOGIN"),
            (r"transfer", "TRANSFER"),
        ]
        for pattern, value in mapping:
            if re.search(pattern, lower):
                return value
    return None


def _bool_value(s: str, fact: str) -> Any:
    lower = s.lower()
    if fact == "event.success":
        if re.search(r"\b(failed|unsuccessful|false)\b", lower):
            return False
        if re.search(r"\b(succeeded|successful|true)\b", lower):
            return True
    if fact == "counterparty.is_new":
        if re.search(r"never paid|not new|first time", lower):
            return True
        if re.search(r"paid before|has paid|paid this payee", lower):
            return False
        if re.search(r"\bnew\b", lower):
            return True
    if fact == "counterparty.confirmed_fraud":
        if re.search(r"not confirmed|not a fraudster|never confirmed", lower):
            return False
        if re.search(r"confirmed|known fraudster", lower):
            return True
    if fact == "txn.geo_is_home":
        if re.search(r"not (?:from )?home|away from home", lower):
            return False
        if re.search(r"from home|at home|is home", lower):
            return True
    return None


def _parse_leaf(s: str) -> dict | None:
    s = _clean(_restore(s))
    if not s:
        return None

    fact = _detect_fact(s)
    if fact is None:
        # Anything the keyword table does not define counts as a missing fact.
        # Keep the rule compilable instead of failing the whole ruleset.
        fact = "unknown." + hashlib.sha1(s.encode("utf-8")).hexdigest()[:12]

    if re.search(r"\bis missing(?: or null)?\s*$", s, re.I):
        return {"fact": fact, "op": "is_missing", "value": None}

    m = re.search(r"contains any of (?:these|the following)(?:,? ignoring case)?\s*:\s*(.*)$", s, re.I)
    if m:
        return {"fact": fact, "op": "contains_any", "value": _quoted(m.group(1)) or _list_value(m.group(1))}

    m = re.search(r"\bis (one of|none of)(?: these| the following)?\s*:?\s*(.*)$", s, re.I)
    if m:
        op = "in" if m.group(1).lower() == "one of" else "not_in"
        return {"fact": fact, "op": op, "value": _list_value(m.group(2))}

    typed = _typed_leaf(s, fact)
    if typed is not None:
        return typed

    if re.search(r"\bis not equal to\b|\bis something other than\b", s, re.I):
        quoted = _quoted(s)
        if quoted:
            return {"fact": fact, "op": "neq", "value": quoted[0]}
        number = re.search(r"-?\d+", s)
        if number:
            return {"fact": fact, "op": "neq", "value": int(number.group(0))}
        enum_value = _enum_value(s, fact)
        if enum_value is not None:
            return {"fact": fact, "op": "neq", "value": enum_value}
        bool_value = _bool_value(s, fact)
        if bool_value is not None:
            return {"fact": fact, "op": "neq", "value": bool_value}
        return None

    bool_value = _bool_value(s, fact)
    if bool_value is not None:
        return {"fact": fact, "op": "eq", "value": bool_value}

    enum_value = _enum_value(s, fact)
    if enum_value is not None:
        return {"fact": fact, "op": "eq", "value": enum_value}

    # A quoted value is always a string and always wins over digit extraction.
    quoted = _quoted(s)
    if quoted:
        return {"fact": fact, "op": "eq", "value": quoted[0]}

    if fact in {
        "event.memo",
        "event.geo",
        "event.merchant.country",
        "event.merchant.category",
        "event.merchant.id",
        "event.biller_category",
        "event.source",
        "event.source_country",
        "event.method",
        "event.counterparty.bank",
        "event.counterparty.name",
        "event.beneficiary.bank",
        "event.beneficiary.name",
        "event.beneficiary.account_id",
        "f.last_memo",
        "f.last_out_memo",
        "f.last_reset_method",
        "f.new_device",
    }:
        quoted = _quoted(s)
        if quoted:
            return {"fact": fact, "op": "eq", "value": quoted[0]}

    numeric = _number_op(s)
    if numeric is not None:
        op, value = numeric
        return {"fact": fact, "op": op, "value": value}

    # Unknown fact with a quoted value.
    if fact.startswith("unknown."):
        quoted = _quoted(s)
        if quoted:
            return {"fact": fact, "op": "eq", "value": quoted[0]}

    return None


# ---------------------------------------------------------------------------
# LLM fallback (Groq)
# ---------------------------------------------------------------------------


def _models() -> list[str]:
    primary = os.getenv("COMPILER_MODEL", "qwen/qwen3.8-27b")
    fallbacks = os.getenv("COMPILER_MODEL_FALLBACKS", "openai/gpt-oss-120b")
    models = [primary] + [part.strip() for part in fallbacks.split(",") if part.strip()]
    seen = set()
    result = []
    for model in models:
        if model not in seen:
            seen.add(model)
            result.append(model)
    return result


async def _groq_chat(
    messages: list[dict], model: str, timeout: float = 4.0
) -> tuple[str | None, str]:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return None, "no_key"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": 700,
        "response_format": {"type": "json_object"},
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers=headers,
                json=payload,
            )
            if response.status_code == 400 and "json" in response.text.lower():
                # Some models reject response_format for a given prompt; retry
                # once without it and rely on the prompt plus JSON extraction.
                fallback_payload = dict(payload)
                fallback_payload.pop("response_format", None)
                response = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers=headers,
                    json=fallback_payload,
                )
    except (httpx.HTTPError, asyncio.TimeoutError) as exc:
        logger.warning("Groq request failed: %s", type(exc).__name__)
        return None, "timeout" if isinstance(exc, asyncio.TimeoutError) else "network"

    if response.status_code == 429:
        retry_after = response.headers.get("retry-after")
        try:
            delay = min(float(retry_after), 0.75) if retry_after else 0.25
        except ValueError:
            delay = 0.25
        await asyncio.sleep(delay)
        logger.warning("Groq 429 rate limit")
        return None, "http_429"
    if response.status_code != 200:
        logger.warning("Groq HTTP %s", response.status_code)
        return None, f"http_{response.status_code}"
    try:
        data = response.json()
        return data["choices"][0]["message"]["content"], ""
    except (KeyError, IndexError, ValueError) as exc:
        logger.warning("Groq response parse failed: %s", type(exc).__name__)
        return None, "parse"


def _extract_json_object(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return None
    return None


def _normalize_fact(name: str) -> str:
    if not isinstance(name, str):
        return "unknown.invalid"
    if name in EVENT_FIELDS or name in KNOWN_FACTS:
        return name
    if name.startswith("event.") or name.startswith("f.") or name.startswith("unknown."):
        return name
    if "f." + name in KNOWN_FEATURES:
        return "f." + name
    aliases = {
        "amount": "event.amount",
        "account_id": "event.account_id",
        "customer.id": "event.customer.id",
        "customer.segment": "event.customer.segment",
        "customer.age_band": "event.customer.age_band",
        "rail": "event.rail",
        "memo": "event.memo",
        "geo": "event.geo",
        "device_id": "event.device_id",
        "card_id": "event.card_id",
        "entry_mode": "event.entry_mode",
        "biller_category": "event.biller_category",
        "source_country": "event.source_country",
        "success": "event.success",
        "verdict": "event.verdict",
        "method": "event.method",
        "is_new": "counterparty.is_new",
        "first_seen_days": "counterparty.first_seen_days",
        "confirmed_fraud": "counterparty.confirmed_fraud",
        "balance": "account.balance",
        "hour": "txn.hour",
        "geo_is_home": "txn.geo_is_home",
        "amount_pct_of_monthly_avg": "txn.amount_pct_of_monthly_avg",
    }
    return aliases.get(name, name)


def _validate_condition(cond: Any, depth: int = 0) -> dict | None:
    if depth > 12 or not isinstance(cond, dict):
        return None
    if "all" in cond:
        children = cond["all"]
        if not isinstance(children, list):
            return None
        parsed = [_validate_condition(child, depth + 1) for child in children]
        if any(child is None for child in parsed):
            return None
        return {"all": parsed}
    if "any" in cond:
        children = cond["any"]
        if not isinstance(children, list):
            return None
        parsed = [_validate_condition(child, depth + 1) for child in children]
        if any(child is None for child in parsed):
            return None
        return {"any": parsed}
    if "not" in cond:
        child = _validate_condition(cond["not"], depth + 1)
        return {"not": child} if child is not None else None

    fact = cond.get("fact")
    op = cond.get("op")
    value = cond.get("value")
    if not isinstance(fact, str) or op not in OPS:
        return None
    fact = _normalize_fact(fact)

    if op == "is_missing":
        return {"fact": fact, "op": op, "value": None}
    if op in {"gt", "gte", "lt", "lte"}:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
    elif op in {"in", "not_in"}:
        if not isinstance(value, list):
            return None
    elif op == "contains_any":
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            return None
    elif op in {"eq", "neq"}:
        if isinstance(value, dict):
            return None
    else:  # pragma: no cover
        return None
    return {"fact": fact, "op": op, "value": value}


def _validate_parts(parts: Any) -> dict | None:
    if not isinstance(parts, dict):
        return None
    when = _validate_condition(parts.get("when"))
    if when is None:
        return None
    then = parts.get("then")
    if not isinstance(then, dict):
        return None
    decision = then.get("decision")
    reason = then.get("reason")
    freeze = then.get("freeze", False)
    stop = parts.get("stop", False)
    if decision not in DECISIONS or reason not in REASONS:
        return None
    if not isinstance(freeze, bool) or not isinstance(stop, bool):
        return None
    return {
        "when": when,
        "then": {"decision": decision, "reason": reason, "freeze": freeze},
        "stop": stop,
    }


async def _llm_compile_meta(text: str) -> tuple[dict | None, str | None, str]:
    """Compile with the LLM, returning (parts, model, error detail)."""
    if os.getenv("NIGHTWATCH_DISABLE_LLM"):
        return None, None, "disabled"
    errors: list[str] = []
    for model in _models():
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Rule text:\n{text}\n\nJSON:"},
        ]
        content, error = await _groq_chat(messages, model)
        if content is None:
            errors.append(f"{model}:{error}")
            continue
        parsed = _extract_json_object(content)
        validated = _validate_parts(parsed)
        if validated is not None:
            return validated, model, ""

        # One corrective retry on invalid JSON/schema.
        errors.append(f"{model}:invalid_json")
        messages = messages + [
            {"role": "assistant", "content": content},
            {
                "role": "user",
                "content": "That output was not a valid compiled rule. Return only the JSON object with keys when, then, stop, using the exact schema and keywords.",
            },
        ]
        content, error = await _groq_chat(messages, model)
        if content is None:
            errors.append(f"{model}:{error}")
            continue
        validated = _validate_parts(_extract_json_object(content))
        if validated is not None:
            return validated, model, "retry_ok"
        errors.append(f"{model}:invalid_json_retry")
    return None, None, ";".join(errors)


async def _llm_compile(text: str) -> dict | None:
    parts, _, _ = await _llm_compile_meta(text)
    return parts


_CACHE: dict[str, dict] = {}
_SEMAPHORE = asyncio.Semaphore(4)
_DISAGREEMENTS: deque[dict] = deque(maxlen=50)


def _has_unknown_fact(condition: dict) -> bool:
    if "fact" in condition:
        return str(condition["fact"]).startswith("unknown.")
    if "all" in condition:
        return any(_has_unknown_fact(child) for child in condition["all"])
    if "any" in condition:
        return any(_has_unknown_fact(child) for child in condition["any"])
    if "not" in condition:
        return _has_unknown_fact(condition["not"])
    return False


def _condition_fact_names(condition: dict) -> set[str]:
    if "fact" in condition:
        return {str(condition["fact"])}
    names: set[str] = set()
    for key in ("all", "any"):
        for child in condition.get(key, []) or []:
            names |= _condition_fact_names(child)
    if "not" in condition:
        names |= _condition_fact_names(condition["not"])
    return names


def _is_strict_valid(parts: dict | None, text: str = "") -> bool:
    """Validate a compilation against the keyword table and the rule text.

    A keyword must be on-table, and a windowed feature's minutes must actually
    appear in the text (the table fixes that window). This stops the LLM from
    winning a disagreement with a real but inapplicable row such as
    f.cp_senders_30m for a 15-minute rule.
    """
    if parts is None:
        return False
    for fact in _condition_fact_names(parts["when"]):
        if fact not in EVENT_FIELDS and fact not in KNOWN_FACTS:
            return False
        match = re.match(r"f\.[a-z0-9_]+?_(\d+)m(?:_inc)?$", fact)
        if match and not re.search(rf"\b{match.group(1)}\b", text):
            return False
    return True


def _is_feature_question(deterministic: dict, llm: dict) -> bool:
    """True when the disagreement is about a feature, _inc variant or window."""
    det_facts = _condition_fact_names(deterministic["when"])
    llm_facts = _condition_fact_names(llm["when"])
    if det_facts != llm_facts:
        return any(fact.startswith("f.") for fact in det_facts | llm_facts)
    return bool(det_facts & KNOWN_FEATURES)


def _choose_compilation(text: str, deterministic: dict | None, llm: dict | None) -> dict | None:
    """Pick one compilation and log every disagreement.

    A `None` (null) result or any `unknown.*` / off-table keyword is invalid.
    When only one side is valid, the valid one wins. When both are valid but
    different, deterministic wins unless the question is about a feature,
    _inc variant or window AND the LLM result passes strict table validation.
    """
    if deterministic is None:
        return llm
    if llm is None:
        return deterministic
    if deterministic == llm:
        return deterministic

    det_valid = _is_strict_valid(deterministic, text)
    llm_valid = _is_strict_valid(llm, text)
    if det_valid != llm_valid:
        chosen = deterministic if det_valid else llm
        reason = "only_valid_side"
    elif not det_valid:
        # Neither side is on-table; keep the deterministic parse (it never
        # invents a keyword) rather than trusting an off-table LLM row.
        chosen = deterministic
        reason = "both_invalid"
    elif _is_feature_question(deterministic, llm) and llm_valid:
        chosen = llm
        reason = "strict_validated_llm_feature"
    else:
        chosen = deterministic
        reason = "deterministic_default"

    source = "deterministic" if chosen is deterministic else "llm"
    _DISAGREEMENTS.append({
        "text": text, "deterministic": deterministic, "llm": llm,
        "chosen": source, "reason": reason,
    })
    logger.warning(
        "Compiler disagreement (%s chosen, reason=%s) on %r: deterministic=%s llm=%s",
        source,
        reason,
        text,
        json.dumps(deterministic, sort_keys=True),
        json.dumps(llm, sort_keys=True),
    )
    return chosen


async def compile_rule_text(text: str) -> dict | None:
    key = hashlib.sha256(text.encode("utf-8")).hexdigest()
    cached = _CACHE.get(key)
    if cached is not None:
        return cached

    deterministic = _validate_parts(parse_rule_text(text))
    if os.getenv("GROQ_API_KEY") and not os.getenv("NIGHTWATCH_DISABLE_LLM"):
        # Both layers in parallel; the request budget in compile_ruleset caps
        # the total time.
        llm_task = asyncio.create_task(_llm_compile(text))
        llm = await llm_task
        validated = _choose_compilation(text, deterministic, llm)
    else:
        validated = deterministic

    if validated is None:
        return None
    _CACHE[key] = validated
    return validated


async def _compile_one(text: str) -> dict | None:
    async with _SEMAPHORE:
        return await compile_rule_text(text)


async def compile_ruleset(rules: dict, timeout: float = 6.0) -> CompiledRuleset | None:
    """Compile every rule (enabled or disabled) in parallel under a hard budget."""
    raw_rules = rules.get("rules", [])
    default = rules.get("default", {})
    try:
        tasks = [_compile_one(rule.get("text", "")) for rule in raw_rules]
        parts = await asyncio.wait_for(asyncio.gather(*tasks), timeout=timeout)
    except (asyncio.TimeoutError, Exception) as exc:
        logger.warning("Ruleset compilation failed: %s", exc)
        return None

    if any(part is None for part in parts):
        return None

    compiled: list[CompiledRule] = []
    for raw, part in zip(raw_rules, parts):
        compiled.append(
            CompiledRule(
                id=raw["id"],
                priority=raw["priority"],
                enabled=raw["enabled"],
                when=part["when"],
                decision=part["then"]["decision"],
                reason=part["then"]["reason"],
                freeze=part["then"]["freeze"],
                stop=part["stop"],
                text=raw.get("text", ""),
            )
        )

    ruleset = CompiledRuleset(
        version=rules.get("version", ""),
        default_decision=default.get("decision", "APPROVE"),
        default_reason=default.get("reason", "NONE"),
        rules=compiled,
    )
    ruleset.all_facts = collect_fact_names(ruleset)
    return ruleset
