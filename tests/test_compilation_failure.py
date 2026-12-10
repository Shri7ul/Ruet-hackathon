"""Compilation-failure behaviour (Rule Language section 1.8)."""

import pytest

from tests.helpers import make_rules, rule, start_event, transfer

BAD_TEXT = "If the moon is full, decline it as mule activity, and keep checking the rest."


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    async def unavailable(text):
        return None

    monkeypatch.setattr("app.compiler._llm_compile", unavailable)


async def test_failed_session_start_creates_session_with_default(client):
    rules = make_rules(
        [rule("R1", 10, BAD_TEXT)],
        default={"decision": "HOLD", "reason": "MULE_ACTIVITY"},
    )
    response = await client.post("/decide", json=start_event(rules=rules))
    assert response.status_code == 422
    assert response.json() == {"error": "COMPILATION_FAILED"}

    # The night exists with its config and accounts but no rules: the raw
    # default applies to every event that reaches the rule engine.
    decision = await client.post("/decide", json=transfer(seq=2))
    assert decision.status_code == 200
    body = decision.json()
    assert body["decision"] == "HOLD"
    assert body["reason_codes"] == ["MULE_ACTIVITY"]
    assert body["matched_rules"] == []


async def test_failed_rules_update_keeps_previous_ruleset(client):
    rules = make_rules(
        [rule("R1", 10, "If the amount is 1000 or more, hold it as mule activity, and keep checking the rest.")]
    )
    assert (await client.post("/decide", json=start_event(rules=rules))).status_code == 200

    update = {
        "session_id": "S-1",
        "seq": 2,
        "type": "RULES_UPDATE",
        "ts": "2026-12-10T22:35:00+06:00",
        "received_at": "2026-12-10T22:35:00+06:00",
        "rules": make_rules([rule("R2", 10, BAD_TEXT)]),
    }
    failed = await client.post("/decide", json=update)
    assert failed.status_code == 422
    assert failed.json() == {"error": "COMPILATION_FAILED"}

    # A duplicate gets the same 422.
    duplicate = await client.post("/decide", json=update)
    assert duplicate.status_code == 422
    assert duplicate.json() == {"error": "COMPILATION_FAILED"}

    # The previous ruleset is still in force.
    decision = await client.post("/decide", json=transfer(seq=3, amount=1000))
    assert decision.status_code == 200
    body = decision.json()
    assert body["decision"] == "HOLD"
    assert body["matched_rules"] == ["R1"]


async def test_session_start_duplicate_is_idempotent(client):
    start = start_event()
    first = await client.post("/decide", json=start)
    second = await client.post("/decide", json=start)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()

    changed = dict(start)
    changed["config"] = dict(start["config"], gap_timeout_ms=2000)
    mismatch = await client.post("/decide", json=changed)
    assert mismatch.status_code == 409
    assert mismatch.json() == {"error": "PAYLOAD_MISMATCH"}
