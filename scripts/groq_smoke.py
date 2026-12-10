"""Live Groq smoke test for the LLM rule compiler.

Forces the LLM path (bypassing the deterministic parser), compiles the two
Night 0 rule texts plus 12 paraphrases, and compares the result with the
deterministic parser. Never prints the API key.

Usage:
    python scripts/groq_smoke.py
    python scripts/groq_smoke.py --repeat 2
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.env import load_dotenv  # noqa: E402

load_dotenv()

from app.compiler import (  # noqa: E402
    _llm_compile_meta,
    _validate_parts,
    parse_rule_text,
)

NIGHT0 = [
    (
        "Night0 R-ATO-02",
        "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, "
        "and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing "
        "payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one, then decline it "
        "as an account takeover, freeze the account, and don't check any further rules.",
    ),
    (
        "Night0 R-ATO-03",
        "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped "
        "60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest.",
    ),
]

PARAPHRASES = [
    (
        "P1 outcome first",
        "Hold it for the analysts as mule activity when the amount is at least 10000 and the rail is RTGS. Keep checking the rest.",
    ),
    (
        "P2 nested all/any",
        "Decline it as an account takeover if either both the amount is at least 50000 and the payee is new, or the customer "
        "has failed to log in 3 or more times in the 30 minutes before this event. Don't check any further rules.",
    ),
    (
        "P3 not over a group",
        "If it is not the case that both the amount is at least 1000 and the rail is RTGS, hold it as mule activity, and keep checking the rest.",
    ),
    (
        "P4 is one of",
        'If the rail is one of "RTGS", "BEFTN", decline it as mule activity, and keep checking the rest.',
    ),
    (
        "P5 is none of",
        'If the merchant country is none of these: "BD", hold it as card testing, and keep checking the rest.',
    ),
    (
        "P6 contains_any Bangla",
        'If the memo contains any of these, ignoring case: "ক্যাশ", "Bonus", decline it as mule activity, and keep checking the rest.',
    ),
    (
        "P7 number type",
        "If the amount is not equal to the number 1, decline it as card testing, and keep checking the rest.",
    ),
    (
        "P8 string type",
        'If the memo is the string "7000", hold it as mule activity, and keep checking the rest.',
    ),
    (
        "P9 empty list",
        "If the rail is one of an empty list of values, which is never true, decline it as mule activity, and keep checking the rest.",
    ),
    (
        "P10 empty group",
        "If all of an empty list of conditions are met, which is always true, approve it with no fraud reason, and keep checking the rest.",
    ),
    (
        "P11 freeze lte",
        "If the amount is 25000 Taka or less, decline it as an account takeover, freeze the account, and don't check any further rules.",
    ),
    (
        "P12 gt and elderly",
        "If the customer is aged 60 or more and the account balance is more than 5000, hold it as a social engineering scam, "
        "and keep checking the rest.",
    ),
]


def compact(value) -> str:
    if value is None:
        return "null"
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


async def compile_with_retry(text: str, retries: int, wait: float):
    last = (None, None, "")
    for attempt in range(retries + 1):
        began = time.perf_counter()
        parts, model, error = await _llm_compile_meta(text)
        elapsed = time.perf_counter() - began
        last = (parts, model, error)
        if not error or "http_429" not in error:
            return parts, model, error, elapsed
        if attempt < retries:
            print(f"  rate limited; waiting {wait:.0f}s before retry {attempt + 1}/{retries}")
            await asyncio.sleep(wait)
    return last[0], last[1], last[2], 0.0


async def main(repeat: int, retries: int, wait: float) -> int:
    cases = NIGHT0 + PARAPHRASES
    mismatches = []
    errors = []
    latencies = []
    models = {}
    rate_limited = 0

    for index, (name, text) in enumerate(cases, 1):
        deterministic = _validate_parts(parse_rule_text(text))
        llm, model, error, elapsed = await compile_with_retry(text, retries, wait)
        latencies.append(elapsed)
        models[model] = models.get(model, 0) + 1
        if error:
            errors.append((name, error))
            if "http_429" in error:
                rate_limited += 1

        equal = deterministic == llm
        print(f"\n[{index}/{len(cases)}] {name}  ({elapsed:.2f}s, model={model or '-'})")
        print(f"  text:          {text}")
        print(f"  deterministic: {compact(deterministic)}")
        print(f"  llm:           {compact(llm)}")
        print(f"  equal:         {equal}")
        if error:
            print(f"  error:         {error}")
        if not equal:
            mismatches.append((name, text, deterministic, llm))

    print("\n=== summary ===")
    print(f"cases: {len(cases)}  equal: {len(cases) - len(mismatches)}  mismatched: {len(mismatches)}")
    print(f"latency: total {sum(latencies):.2f}s  max {max(latencies):.2f}s  mean {sum(latencies) / len(latencies):.2f}s")
    print(f"models: {models}  rate_limited_cases: {rate_limited}")
    if errors:
        print("errors:")
        for name, error in errors:
            print(f"  {name}: {error}")
    if mismatches:
        print("\nmismatches:")
        for name, text, deterministic, llm in mismatches:
            print(f"\n{name}\n  {text}\n  deterministic: {compact(deterministic)}\n  llm:           {compact(llm)}")
    return 0 if not mismatches and not errors else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=1, help="run the whole set N times")
    parser.add_argument("--retries", type=int, default=2, help="retries after a 429")
    parser.add_argument("--retry-wait", type=float, default=20.0, help="seconds between 429 retries")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.repeat, args.retries, args.retry_wait)))
