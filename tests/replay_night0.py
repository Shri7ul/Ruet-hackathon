"""Replay Night 0 against a running Night Watch server.

Usage:
    python tests/replay_night0.py [--base-url http://localhost:8000]

It sends the file's deliveries in file order, except out-of-order waves, which
are sent concurrently in the order given by waves[].order, ~50 ms apart. It
then compares every graded field. Run twice with fresh session ids to check
isolation.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
NIGHT_FILE = ROOT / "Docs" / "Night_Watch_Night_0.json"

GRADED_FIELDS = ["decision", "reason_codes", "matched_rules", "actions", "balance_after"]


def compare(delivery: dict, response: httpx.Response) -> list[str]:
    problems: list[str] = []
    expected_status = delivery["status"]
    if response.status_code != expected_status:
        problems.append(f"status {response.status_code} != {expected_status}")
        return problems
    try:
        actual = response.json()
    except Exception:
        problems.append(f"body is not JSON: {response.text[:200]}")
        return problems

    expected = delivery["body"]
    if "error" in expected:
        if actual != expected:
            problems.append(f"error body {actual} != {expected}")
        return problems

    for field in GRADED_FIELDS:
        if field in expected and actual.get(field) != expected[field]:
            problems.append(f"{field}: {actual.get(field)!r} != {expected[field]!r}")
    expected_facts = expected.get("facts")
    if expected_facts is not None:
        actual_facts = actual.get("facts")
        if actual_facts != expected_facts:
            problems.append(f"facts: {actual_facts!r} != {expected_facts!r}")
    return problems


async def send(client: httpx.AsyncClient, delivery: dict, session_id: str):
    event = json.loads(json.dumps(delivery["event"]))
    event["session_id"] = session_id
    return await client.post("/decide", json=event, timeout=10.0)


async def replay(base_url: str, run_label: str) -> bool:
    night = json.loads(NIGHT_FILE.read_text(encoding="utf-8"))
    deliveries = night["deliveries"]
    waves = night.get("waves", [])
    session_id = f"S-014-{run_label}"

    print(f"\n=== Night 0 replay: {run_label} (session {session_id}) ===")
    failures = 0
    handled_seqs: set[int] = set()

    async with httpx.AsyncClient(base_url=base_url) as client:
        health = await client.get("/health", timeout=10.0)
        if health.status_code != 200 or health.json() != {"status": "ok"}:
            print(f"FAIL /health -> {health.status_code} {health.text[:200]}")
            return False

        index = 0
        while index < len(deliveries):
            delivery = deliveries[index]
            event = delivery["event"]
            seq = event["seq"]
            if seq in handled_seqs:
                index += 1
                continue

            if delivery.get("wave") == "ooo":
                block = delivery.get("block", 0)
                block_deliveries = [
                    d for d in deliveries
                    if d.get("wave") == "ooo" and d.get("block", 0) == block
                ]
                order = waves[block]["order"] if block < len(waves) else [
                    d["event"]["seq"] for d in block_deliveries
                ]
                by_seq = {d["event"]["seq"]: d for d in block_deliveries}
                tasks = []
                for order_index, order_seq in enumerate(order):
                    if order_index:
                        await asyncio.sleep(0.05)
                    tasks.append(asyncio.create_task(send(client, by_seq[order_seq], session_id)))
                results = await asyncio.gather(*tasks)
                for order_seq, response in zip(order, results):
                    d = by_seq[order_seq]
                    problems = compare(d, response)
                    status_text = "OK" if not problems else "FAIL"
                    print(f"  seq {order_seq:>2} {d['event']['type']:<16} {status_text}")
                    for problem in problems:
                        print(f"       {problem}")
                        failures += 1
                    handled_seqs.add(order_seq)
                index += 1
                continue

            response = await send(client, delivery, session_id)
            problems = compare(delivery, response)
            status_text = "OK" if not problems else "FAIL"
            print(f"  seq {seq:>2} {event['type']:<16} {status_text}")
            for problem in problems:
                print(f"       {problem}")
                failures += 1
            handled_seqs.add(seq)
            index += 1

    if failures:
        print(f"RESULT {run_label}: {failures} mismatch(es)")
        return False
    print(f"RESULT {run_label}: all deliveries match")
    return True


async def main_async(base_url: str) -> int:
    first = await replay(base_url, "R1")
    second = await replay(base_url, "R2")
    return 0 if first and second else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    args = parser.parse_args()
    return asyncio.run(main_async(args.base_url.rstrip("/")))


if __name__ == "__main__":
    sys.exit(main())
