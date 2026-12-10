import copy
import json

import pytest

from tests.helpers import (
    analyst_verdict,
    customer,
    login,
    make_rules,
    start_event,
    transfer,
)


async def post(client, event):
    return await client.post("/decide", json=event)


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json() == {"error": code}


async def test_health(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_malformed_json(client):
    response = await client.post("/decide", content=b"{not json")
    assert_error(response, 400, "MALFORMED_JSON")
    response = await client.post("/decide", content=b"[]")
    assert_error(response, 400, "MALFORMED_JSON")
    response = await client.post("/decide", content=b"null")
    assert_error(response, 400, "MALFORMED_JSON")
    response = await client.post("/decide", content=b"")
    assert_error(response, 400, "MALFORMED_JSON")


@pytest.mark.parametrize("field", ["session_id", "seq", "type", "ts"])
async def test_missing_envelope_fields(client, field):
    event = start_event()
    del event[field]
    assert_error(await post(client, event), 400, "MISSING_FIELD")


@pytest.mark.parametrize("field", ["session_id", "seq", "type", "ts"])
async def test_null_envelope_fields(client, field):
    event = start_event()
    event[field] = None
    assert_error(await post(client, event), 400, "MISSING_FIELD")


async def test_invalid_envelope_types(client):
    event = start_event()
    event["seq"] = True
    assert_error(await post(client, event), 400, "INVALID_FIELD")
    event = start_event()
    event["seq"] = 0
    assert_error(await post(client, event), 400, "INVALID_FIELD")
    event = start_event()
    event["seq"] = 1.0
    assert_error(await post(client, event), 400, "INVALID_FIELD")
    event = start_event()
    event["session_id"] = 5
    assert_error(await post(client, event), 400, "INVALID_FIELD")
    event = start_event()
    event["ts"] = "2026-02-30T22:30:00+06:00"
    assert_error(await post(client, event), 400, "INVALID_FIELD")
    event = start_event()
    event["received_at"] = "not-a-time"
    assert_error(await post(client, event), 400, "INVALID_FIELD")


async def test_unknown_type(client):
    event = start_event()
    event["type"] = "NOT_A_TYPE"
    assert_error(await post(client, event), 400, "UNKNOWN_TYPE")


async def test_unknown_session(client):
    event = login(session_id="missing")
    assert_error(await post(client, event), 400, "UNKNOWN_SESSION")


async def test_type_field_validation(client):
    await post(client, start_event())

    event = login(seq=2)
    del event["customer"]
    assert_error(await post(client, event), 400, "MISSING_FIELD")

    event = login(seq=2)
    event["customer"] = customer(segment="ALIEN")
    assert_error(await post(client, event), 400, "INVALID_FIELD")

    event = login(seq=2)
    event["success"] = 1
    assert_error(await post(client, event), 400, "INVALID_FIELD")

    event = login(seq=2)
    event["customer"] = customer(age_band="99")
    assert_error(await post(client, event), 400, "INVALID_FIELD")

    event = login(seq=2)
    event["customer"] = customer(avg_monthly_out="30000")
    assert_error(await post(client, event), 400, "INVALID_FIELD")


async def test_amount_validation(client):
    await post(client, start_event())
    for amount in [0, -1, 1.5, True, "100"]:
        event = transfer(seq=2, amount=amount)
        assert_error(await post(client, event), 400, "INVALID_FIELD")


async def test_transfer_field_validation(client):
    await post(client, start_event())

    event = transfer(seq=2, rail="CHEQUE")
    assert_error(await post(client, event), 400, "INVALID_FIELD")

    event = transfer(seq=2)
    del event["counterparty"]["first_seen"]
    assert_error(await post(client, event), 400, "MISSING_FIELD")

    event = transfer(seq=2)
    event["counterparty"]["first_seen"] = "2026-02-30"
    assert_error(await post(client, event), 400, "INVALID_FIELD")

    event = transfer(seq=2)
    event["memo"] = 5
    assert_error(await post(client, event), 400, "INVALID_FIELD")


async def test_unknown_account(client):
    await post(client, start_event())
    event = transfer(seq=2, account_id="A-999")
    assert_error(await post(client, event), 400, "UNKNOWN_ACCOUNT")

    event = transfer(
        seq=2,
        rail="INTERNAL",
        counterparty={"account_id": "A-999", "bank": "B", "name": "N", "first_seen": None},
    )
    assert_error(await post(client, event), 400, "UNKNOWN_ACCOUNT")


async def test_invalid_event_does_not_consume_seq(client):
    await post(client, start_event())

    bad = login(seq=2)
    bad["success"] = "yes"
    assert_error(await post(client, bad), 400, "INVALID_FIELD")

    good = login(seq=2)
    response = await post(client, good)
    assert response.status_code == 200
    assert response.json()["decision"] == "ACK"


async def test_non_money_ack(client):
    await post(client, start_event())
    response = await post(client, login(seq=2))
    assert response.status_code == 200
    assert response.json() == {
        "decision": "ACK",
        "reason_codes": ["NONE"],
        "matched_rules": [],
        "actions": [],
    }


async def test_session_start_duplicate_and_mismatch(client):
    start = start_event()
    first = await post(client, start)
    assert first.status_code == 200
    assert first.json()["decision"] == "ACK"

    # Same payload, different received_at: still the same stored answer.
    duplicate = copy.deepcopy(start)
    duplicate["received_at"] = "2026-12-10T22:31:00+06:00"
    second = await post(client, duplicate)
    assert second.status_code == 200
    assert second.json() == first.json()

    changed = copy.deepcopy(start)
    changed["config"]["hold_capacity_per_hour"] = 99
    mismatch = await post(client, changed)
    assert_error(mismatch, 409, "PAYLOAD_MISMATCH")


async def test_session_start_validation_failure_creates_no_session(client):
    bad = start_event()
    bad["config"]["gap_timeout_ms"] = "fast"
    assert_error(await post(client, bad), 400, "INVALID_FIELD")
    # The same session can still be started validly with seq 1.
    response = await post(client, start_event())
    assert response.status_code == 200
    assert response.json()["decision"] == "ACK"


async def test_analyst_verdict_missing_ref(client):
    await post(client, start_event())
    event = analyst_verdict(seq=2)
    del event["ref_seq"]
    assert_error(await post(client, event), 400, "MISSING_FIELD")


async def test_extra_fields_ignored(client):
    await post(client, start_event())
    event = login(seq=2)
    event["something_extra"] = {"x": 1}
    response = await post(client, event)
    assert response.status_code == 200
