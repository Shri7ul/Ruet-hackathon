import asyncio

from app.main import SESSIONS
from tests.helpers import (
    login,
    make_rules,
    rule,
    start_event,
    transfer,
)


async def post(client, event):
    return await client.post("/decide", json=event)


async def test_out_of_order_buffered_event_gets_processed_in_order(client):
    await post(client, start_event(gap_timeout_ms=1000))
    # seq 3 arrives first and must wait for seq 2.
    task3 = asyncio.create_task(post(client, login(seq=3, ts="2026-12-10T22:50:00+06:00")))
    await asyncio.sleep(0.02)
    r2 = await post(client, login(seq=2, ts="2026-12-10T22:40:00+06:00"))
    r3 = await task3
    assert r2.status_code == 200 and r2.json()["decision"] == "ACK"
    assert r3.status_code == 200 and r3.json()["decision"] == "ACK"


async def test_gap_gives_up_and_late_copy_is_stale_without_effect(client):
    await post(client, start_event(gap_timeout_ms=120))
    task4 = asyncio.create_task(
        post(client, transfer(seq=4, ts="2026-12-10T23:00:00+06:00", amount=1000))
    )
    r4 = await asyncio.wait_for(task4, timeout=2.0)
    assert r4.status_code == 200

    late = await post(client, login(seq=3, ts="2026-12-10T22:50:00+06:00"))
    assert late.status_code == 409
    assert late.json() == {"error": "STALE_SEQ"}

    session = SESSIONS["S-1"]
    assert 3 not in session.processed
    assert 3 in session.given_up
    assert all(item.event["seq"] != 3 for item in session.history)


async def test_duplicate_buffered_event_shares_future(client):
    await post(client, start_event(gap_timeout_ms=1000))
    event = transfer(seq=4, ts="2026-12-10T23:00:00+06:00", amount=1000)
    first = asyncio.create_task(post(client, event))
    await asyncio.sleep(0.02)
    duplicate = asyncio.create_task(post(client, event))
    await asyncio.sleep(0.02)

    assert (await post(client, login(seq=2, ts="2026-12-10T22:40:00+06:00"))).status_code == 200
    assert (await post(client, login(seq=3, ts="2026-12-10T22:50:00+06:00"))).status_code == 200
    r1 = await first
    r2 = await duplicate
    assert r1.status_code == 200
    assert r1.json() == r2.json()


async def test_duplicate_buffered_event_with_different_payload(client):
    await post(client, start_event(gap_timeout_ms=1000))
    event = transfer(seq=4, ts="2026-12-10T23:00:00+06:00", amount=1000)
    first = asyncio.create_task(post(client, event))
    await asyncio.sleep(0.02)

    changed = transfer(seq=4, ts="2026-12-10T23:00:00+06:00", amount=2000)
    mismatch = await post(client, changed)
    assert mismatch.status_code == 409
    assert mismatch.json() == {"error": "PAYLOAD_MISMATCH"}

    await post(client, login(seq=2, ts="2026-12-10T22:40:00+06:00"))
    await post(client, login(seq=3, ts="2026-12-10T22:50:00+06:00"))
    assert (await first).status_code == 200


async def test_duplicate_after_rules_change_returns_stored_response(client):
    rules = make_rules([rule("R1", 10, "If the amount is 1000 or more, decline it as card testing, and keep checking the rest.")])
    await post(client, start_event(rules=rules))
    event = transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=5000)
    first = await post(client, event)
    assert first.status_code == 200
    assert first.json()["decision"] == "DECLINE"

    update = {
        "session_id": "S-1",
        "seq": 3,
        "type": "RULES_UPDATE",
        "ts": "2026-12-10T22:45:00+06:00",
        "received_at": "2026-12-10T22:45:00+06:00",
        "rules": make_rules([], version="R-2"),
    }
    assert (await post(client, update)).status_code == 200

    duplicate = await post(client, event)
    assert duplicate.status_code == 200
    assert duplicate.json() == first.json()

    changed = transfer(seq=2, ts="2026-12-10T22:40:00+06:00", amount=6000)
    mismatch = await post(client, changed)
    assert mismatch.status_code == 409
    assert mismatch.json() == {"error": "PAYLOAD_MISMATCH"}


async def test_sessions_are_isolated(client):
    await post(client, start_event(session_id="S-1", balance=100000))
    await post(client, start_event(session_id="S-2", balance=5000))
    r1 = await post(client, transfer(session_id="S-1", seq=2, amount=90000))
    r2 = await post(client, transfer(session_id="S-2", seq=2, amount=90000))
    assert r1.json()["decision"] == "APPROVE"
    assert r1.json()["balance_after"] == 10000
    assert r2.json()["decision"] == "DECLINE"
    assert r2.json()["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert r2.json()["balance_after"] == 5000


async def test_sequence_one_duplicate_after_progress(client):
    start = start_event()
    first = await post(client, start)
    await post(client, login(seq=2))
    duplicate = await post(client, start)
    assert duplicate.status_code == 200
    assert duplicate.json() == first.json()
