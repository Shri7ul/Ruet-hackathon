"""Burst/load check for the deployed or local Night Watch API.

Fires several sessions at once, each with a 30-request burst of concurrent
money-out events, and verifies:
  * every response is HTTP 200 within the 8-second budget;
  * the ledger never overdraws under concurrency;
  * sessions do not share state.

Usage:
    python tests/load_test.py --base-url http://127.0.0.1:8000
"""

import argparse
import asyncio
import json
import time
import uuid

import httpx

SESSIONS = 5
BURST = 30
AMOUNT = 5000
BALANCE = 100000


def customer():
    return {
        "id": "C-LOAD",
        "segment": "SALARIED",
        "age_band": "26-35",
        "account_age_days": 900,
        "last_active_days": 1,
        "avg_monthly_out": 40000,
        "home_geo": "Dhaka",
    }


def session_start(session_id, seq, ts, account_id):
    return {
        "session_id": session_id,
        "seq": seq,
        "received_at": ts,
        "ts": ts,
        "type": "SESSION_START",
        "config": {
            "night_start": ts,
            "night_end": "2026-12-11T04:00:00+06:00",
            "hold_capacity_per_hour": 1000,
            "gap_timeout_ms": 1500,
            "accounts": [
                {"account_id": account_id, "customer_id": "C-LOAD", "balance": BALANCE}
            ],
            "rules": {"version": "L-1", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []},
        },
    }


def transfer(session_id, seq, ts, account_id):
    return {
        "session_id": session_id,
        "seq": seq,
        "received_at": ts,
        "ts": ts,
        "type": "TRANSFER",
        "account_id": account_id,
        "customer": customer(),
        "amount": AMOUNT,
        "rail": "NPSB",
        "geo": "Dhaka",
        "device_id": "D-1",
        "counterparty": {"account_id": "CP-9", "bank": "DBBL", "name": "Karim", "first_seen": "2026-01-01"},
    }


def ts_at(second):
    return f"2026-12-10T22:{30 + second // 60:02d}:{second % 60:02d}+06:00"


async def run_session(client, index, burst, results):
    session_id = f"LOAD-{index}-{uuid.uuid4().hex[:6]}"
    account_id = f"A-LOAD-{index}"
    start = session_start(session_id, 1, ts_at(0), account_id)
    response = await client.post("/decide", json=start)
    assert response.status_code == 200, response.text

    latencies = []
    decisions = []

    async def send(event):
        began = time.perf_counter()
        response = await client.post("/decide", json=event)
        latencies.append(time.perf_counter() - began)
        body = response.json()
        decisions.append((response.status_code, body.get("decision"), body.get("reason_codes")))
        return response

    events = [transfer(session_id, seq, ts_at(seq), account_id) for seq in range(2, 2 + burst)]
    await asyncio.gather(*(send(event) for event in events))
    results[index] = {
        "session_id": session_id,
        "latencies": latencies,
        "decisions": decisions,
    }


async def main(base_url, sessions, burst):
    expected_approves = min(burst, BALANCE // AMOUNT)
    async with httpx.AsyncClient(base_url=base_url, timeout=20.0) as client:
        results = {}
        began = time.perf_counter()
        await asyncio.gather(*(run_session(client, i, burst, results) for i in range(sessions)))
        wall = time.perf_counter() - began

    failures = []
    all_latencies = []
    for index, result in sorted(results.items()):
        latencies = result["latencies"]
        all_latencies.extend(latencies)
        statuses = {status for status, _, _ in result["decisions"]}
        approved = sum(1 for _, decision, _ in result["decisions"] if decision == "APPROVE")
        insufficient = sum(
            1 for _, _, reasons in result["decisions"] if reasons and "INSUFFICIENT_FUNDS" in reasons
        )
        print(
            f"session {index}: {len(latencies)} replies, max {max(latencies):.3f}s, "
            f"statuses={sorted(statuses)}, approve={approved}, insufficient={insufficient}"
        )
        if statuses != {200}:
            failures.append(f"session {index}: non-200 statuses {statuses}")
        if max(latencies) >= 8.0:
            failures.append(f"session {index}: latency {max(latencies):.3f}s >= 8s")
        if approved != expected_approves:
            failures.append(f"session {index}: approve {approved} != {expected_approves}")
        if insufficient != burst - expected_approves:
            failures.append(
                f"session {index}: insufficient {insufficient} != {burst - expected_approves}"
            )

    print(
        f"\n{sessions} sessions x {burst} concurrent requests: wall {wall:.2f}s, "
        f"max latency {max(all_latencies):.3f}s, p95 "
        f"{sorted(all_latencies)[int(len(all_latencies) * 0.95) - 1]:.3f}s"
    )
    if failures:
        for failure in failures:
            print("FAIL:", failure)
        raise SystemExit(1)
    print("LOAD TEST PASSED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--sessions", type=int, default=SESSIONS)
    parser.add_argument("--burst", type=int, default=BURST)
    args = parser.parse_args()
    asyncio.run(main(args.base_url, args.sessions, args.burst))
