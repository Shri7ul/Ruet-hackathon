"""Cross-check the 30 fresh tricky texts: deterministic parser vs Groq LLM.

Prints every disagreement with the rule text and both compiled JSON objects.
The API key is read from .env and is never printed or logged.

Usage:
    python scripts/tricky_smoke.py --pause 15 --retries 3 --retry-wait 20
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.env import load_dotenv  # noqa: E402

load_dotenv()

from app.compiler import (  # noqa: E402
    _llm_compile_meta,
    _validate_parts,
    parse_rule_text,
)
from tests.tricky_texts import TRICKY  # noqa: E402


def compact(value) -> str:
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


async def main(pause: float, retries: int, wait: float, only: set[str] | None = None) -> int:
    disagreements = []
    latencies = []
    models: dict[str, int] = {}
    rate_limited = 0
    errors = []
    cases = [
        case for case in TRICKY
        if not only or any(case[0] == token or case[0].startswith(token + " ") for token in only)
    ]

    for index, (name, text, expected) in enumerate(cases, 1):
        deterministic = _validate_parts(parse_rule_text(text))
        llm, model, error, elapsed = await compile_with_retry(text, retries, wait)
        latencies.append(elapsed)
        models[model or "-"] = models.get(model or "-", 0) + 1
        if error:
            errors.append((name, error))
            if "http_429" in error:
                rate_limited += 1

        det_ok = deterministic == expected
        llm_ok = llm == expected
        same = deterministic == llm
        print(f"\n[{index}/{len(cases)}] {name}  ({elapsed:.2f}s, model={model or '-'})")
        print(f"  deterministic == expected: {det_ok}")
        print(f"  llm           == expected: {llm_ok}")
        print(f"  deterministic == llm     : {same}")
        if error:
            print(f"  error: {error}")
        if not (det_ok and llm_ok and same):
            disagreements.append((name, text, expected, deterministic, llm, error))
            print(f"  text:          {text}")
            print(f"  expected:      {compact(expected)}")
            print(f"  deterministic: {compact(deterministic)}")
            print(f"  llm:           {compact(llm)}")
        if index < len(cases) and pause > 0:
            await asyncio.sleep(pause)

    print("\n=== summary ===")
    print(f"cases: {len(cases)}")
    print(f"disagreements: {len(disagreements)}  errors: {len(errors)}  rate_limited: {rate_limited}")
    print(f"latency: total {sum(latencies):.2f}s  max {max(latencies):.2f}s  mean {sum(latencies) / len(latencies):.2f}s")
    print(f"models: {models}")
    if errors:
        print("errors:")
        for name, error in errors:
            print(f"  {name}: {error}")
    if disagreements:
        print("\ndisagreements:")
        for name, text, expected, det, llm, error in disagreements:
            print(f"\n{name}\n  text:          {text}"
                  f"\n  expected:      {compact(expected)}"
                  f"\n  deterministic: {compact(det)}"
                  f"\n  llm:           {compact(llm)}"
                  f"\n  error:         {error or '-'}")
    return 0 if not disagreements else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pause", type=float, default=15.0, help="seconds between Groq calls")
    parser.add_argument("--retries", type=int, default=3, help="retries after a 429")
    parser.add_argument("--retry-wait", type=float, default=20.0, help="seconds between 429 retries")
    parser.add_argument("--only", type=str, default="", help="comma-separated case names to re-run")
    args = parser.parse_args()
    only = {part.strip() for part in args.only.split(",") if part.strip()} or None
    raise SystemExit(asyncio.run(main(args.pause, args.retries, args.retry_wait, only)))
