"""Systematic 57-row x 6-phrasing x 4-comparison compiler cross-check.

Phrasing 1 for every row is the keyword-table sentence itself. Phrasings 2-6
are mechanical desk-style transformations of that sentence, so the sweep is
generated rather than hand-picked.

Deterministic cases are all run locally. LLM cases can be capped with --limit
because the free Groq tier is rate limited; cases are selected by a fixed
stride so every row, every phrasing and every comparison form is covered.

The key is read from the environment/.env by app.compiler; it is never logged.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.env import load_dotenv  # noqa: E402

load_dotenv()

from app.compiler import (  # noqa: E402
    KNOWN_FACTS,
    _llm_compile_meta,
    _validate_parts,
    parse_rule_text,
)

TABLE = Path(__file__).resolve().parent.parent / "app" / "keyword_table.md"

NUM_COMPARISONS = [
    ("is 2 or more", "gte", 2),
    ("is at most 3", "lte", 3),
    ("is more than 4", "gt", 4),
    ("is less than 5", "lt", 5),
]
BOOL_COMPARISONS = [
    ("is true", "eq", True),
    ("is false", "eq", False),
    ("is missing or null", "is_missing", None),
    ("is one of true and false", "in", [True, False]),
]
STRING_COMPARISONS = [
    ('is "Rent"', "eq", "Rent"),
    ("is missing or null", "is_missing", None),
    ('is one of "Rent" or "Fee"', "in", ["Rent", "Fee"]),
    ('contains any of these: "rent", "fee"', "contains_any", ["rent", "fee"]),
]
BOOL_FACTS = {
    "counterparty.is_new",
    "counterparty.confirmed_fraud",
    "txn.geo_is_home",
}
STRING_FACTS = {
    "f.last_memo", "f.last_out_memo", "f.last_reset_method", "f.new_device",
}


def table_rows() -> dict[str, str]:
    rows: dict[str, str] = {}
    for line in TABLE.read_text(encoding="utf-8").splitlines():
        match = re.match(r"\| ([a-z][a-z0-9_.]*) \| (.+?) \|", line)
        if match and match.group(1) in KNOWN_FACTS:
            rows[match.group(1)] = match.group(2)
    return rows


def _base_phrase(keyword: str, rows: dict[str, str]) -> str:
    desc = rows.get(keyword, "")
    if keyword == "f.out_sum_30m_inc":
        return "The sum of amount over outgoing payments from the same account in the 30 minutes before this event, including this one"
    if keyword == "f.senders_to_cp_60m":
        return "Number of different account_id values among the transfers to the same payee account in the 60 minutes before this event, current counts"
    if desc.startswith("Same, "):
        window = re.search(r"(\d+) minutes", desc).group(1)
        base_keyword = "f.out_count_10m"
        if keyword.startswith("f.out_sum"):
            base_keyword = "f.out_sum_15m"
        base = rows[base_keyword].split(";")[0]
        base = re.sub(r"\b\d+ minutes\b", f"{window} minutes", base, count=1)
        return base.split(".")[0].rstrip(".")
    return desc.split(";")[0].split(".")[0].rstrip(".")


def phrasings(keyword: str, rows: dict[str, str]) -> list[str]:
    base = _base_phrase(keyword, rows)
    variants = [base]

    def add(text: str) -> None:
        text = re.sub(r"\s+", " ", text).strip().rstrip(".")
        if text and text not in variants:
            variants.append(text)

    # P2: "in the last N minutes"
    add(re.sub(r"in the (\d+) minutes before (?:this event|this one)",
               r"in the last \1 minutes", base, flags=re.I))
    # P3: "over the past N minutes before this one"
    add(re.sub(r"in the (\d+) minutes before (?:this event|this one)",
               r"over the past \1 minutes before this one", base, flags=re.I))
    # P4: spoken count/sum/largest/minutes alternatives
    alt = base
    alt = re.sub(r"^Number of ", "How many ", alt, flags=re.I)
    alt = re.sub(r"^The number of ", "How many ", alt, flags=re.I)
    alt = re.sub(r"^Sum of amount over ", "Total amount of ", alt, flags=re.I)
    alt = re.sub(r"^Largest amount among ", "Maximum amount of ", alt, flags=re.I)
    alt = re.sub(r"^Whole minutes since ", "Minutes since ", alt, flags=re.I)
    add(alt)
    # P5: "this" instead of "the same"
    add(re.sub(r"the same (payee account|account|customer|card|device)",
               lambda m: "this " + m.group(1), base, flags=re.I))
    # P5b: "during the last N minutes" as another window spelling
    add(re.sub(r"in the (\d+) minutes before (?:this event|this one)",
               r"during the last \1 minutes", base, flags=re.I))
    # P6: current-event wording made explicit (or removed for non-inc)
    if keyword.endswith("_inc") or keyword in {
        "f.agents_90m", "f.cp_senders_30m", "f.senders_15m",
        "f.senders_to_cp_60m", "f.card_max_120m",
    }:
        add(base + ", counting this one")
    else:
        add(base.replace(", current does not count", ""))

    # Fill any remaining slots with further harmless desk-style spellings.
    if len(variants) < 6:
        add(re.sub(r"^The memo of ", "Memo of ", base, flags=re.I))
    if len(variants) < 6:
        add(re.sub(r"^Number of different ", "Count of distinct ", base, flags=re.I))
    if len(variants) < 6:
        add(re.sub(r"^The (\w[\w ]*?) of the latest earlier", r"What was the latest earlier \1 of the", base, flags=re.I))
    fillers = [
        " for this event", " of this session", " for this customer", " in this night",
        " before this event", " at this moment", " for tonight", " on this account",
    ]
    for filler in fillers:
        if len(variants) >= 6:
            break
        add(base + filler)
    return variants[:6]


def comparisons(keyword: str) -> list[tuple[str, str, object]]:
    if keyword in STRING_FACTS:
        return STRING_COMPARISONS
    if keyword in BOOL_FACTS:
        return BOOL_COMPARISONS
    return NUM_COMPARISONS


def all_cases() -> list[dict]:
    rows = table_rows()
    cases = []
    for keyword in sorted(KNOWN_FACTS):
        phrase_list = phrasings(keyword, rows)
        for phrasing_index, phrasing in enumerate(phrase_list):
            for comp_index, (words, op, value) in enumerate(comparisons(keyword)):
                text = f"If {phrasing} {words}, approve it with no fraud reason, and keep checking the rest."
                cases.append({
                    "keyword": keyword,
                    "phrasing_index": phrasing_index,
                    "comparison_index": comp_index,
                    "phrasing": phrasing,
                    "comparison": words,
                    "expected_op": op,
                    "expected_value": value,
                    "text": text,
                })
    return cases


def check(parts: dict | None, case: dict) -> str | None:
    if parts is None:
        return "null"
    when = parts.get("when", {})
    if "fact" in when:
        facts = [when]
    elif "all" in when:
        facts = [c for c in when["all"] if isinstance(c, dict) and "fact" in c]
    elif "any" in when:
        facts = [c for c in when["any"] if isinstance(c, dict) and "fact" in c]
    else:
        return "null"
    if any(str(c["fact"]).startswith("unknown.") for c in facts):
        return "unknown"
    if len(facts) != 1:
        return "compound"
    leaf = facts[0]
    if leaf["fact"] != case["keyword"]:
        return "wrong_fact:" + str(leaf["fact"])
    if leaf["op"] != case["expected_op"] or leaf["value"] != case["expected_value"]:
        return f"wrong_value:{leaf['op']}={leaf['value']!r}"
    return None


async def run_llm(cases: list[dict], pause: float) -> list[dict]:
    results = []
    for index, case in enumerate(cases):
        parts, model, error = await _llm_compile_meta(case["text"])
        issue = check(parts, case)
        results.append({
            "keyword": case["keyword"],
            "phrasing_index": case["phrasing_index"],
            "comparison_index": case["comparison_index"],
            "text": case["text"],
            "expected": {
                "fact": case["keyword"], "op": case["expected_op"],
                "value": case["expected_value"],
            },
            "llm_issue": issue,
            "llm_output": parts,
            "model": model,
            "error": error,
        })
        if (index + 1) % 25 == 0:
            print(f"LLM {index + 1}/{len(cases)} done", file=sys.stderr, flush=True)
        if pause:
            await asyncio.sleep(pause)
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["deterministic", "llm"], default="deterministic")
    parser.add_argument("--limit", type=int, default=0, help="max LLM cases (stride sample)")
    parser.add_argument("--pause", type=float, default=0.0)
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    cases = all_cases()
    print(f"rows={len(KNOWN_FACTS)} phrasings=6 comparisons=4 cases={len(cases)}")

    if args.phase == "deterministic":
        issues = []
        for case in cases:
            parts = _validate_parts(parse_rule_text(case["text"]))
            issue = check(parts, case)
            if issue:
                issues.append({
                    "keyword": case["keyword"],
                    "phrasing_index": case["phrasing_index"],
                    "comparison_index": case["comparison_index"],
                    "text": case["text"],
                    "expected": {
                        "fact": case["keyword"], "op": case["expected_op"],
                        "value": case["expected_value"],
                    },
                    "issue": issue,
                    "output": parts,
                })
        counts: dict[str, int] = {}
        for item in issues:
            key = item["issue"].split(":")[0]
            counts[key] = counts.get(key, 0) + 1
        print(f"deterministic mismatches={len(issues)} counts={counts}")
        for item in issues:
            print(json.dumps(item, ensure_ascii=False, default=str))
        if args.out:
            Path(args.out).write_text(json.dumps(issues, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        return

    selected = cases
    if args.limit and args.limit < len(cases):
        stride = len(cases) / args.limit
        selected = [cases[int(i * stride)] for i in range(args.limit)]
    print(f"LLM cases selected={len(selected)}")
    results = asyncio.run(run_llm(selected, args.pause))
    issues = [r for r in results if r["llm_issue"]]
    print(f"LLM issues={len(issues)} of {len(results)}")
    for item in issues:
        print(json.dumps(item, ensure_ascii=False, default=str))
    if args.out:
        Path(args.out).write_text(json.dumps(results, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
