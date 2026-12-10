"""Table-driven audit of every event type, event field and built-in fact.

Two or three plain-English phrasings per keyword row of the Rule Language
keyword table, each with one assertion on the complete compiled leaf.
"""

import pytest

from app.compiler import _validate_parts, parse_rule_text

SUFFIX = ", approve it with no fraud reason, and keep checking the rest."


def leaf(fact, op="eq", value=None):
    return {"fact": fact, "op": op, "value": value}


# (phrase, expected compiled leaf)
PHRASINGS: list[tuple[str, dict]] = [
    # ---- event types -----------------------------------------------------
    ("it's a login", leaf("event.type", value="LOGIN")),
    ("this is a login", leaf("event.type", value="LOGIN")),
    ("it's a device change", leaf("event.type", value="DEVICE_CHANGE")),
    ("the event is a device change", leaf("event.type", value="DEVICE_CHANGE")),
    ("it's a SIM swap", leaf("event.type", value="SIM_SWAP")),
    ("this is a SIM swap", leaf("event.type", value="SIM_SWAP")),
    ("it's a password reset", leaf("event.type", value="PASSWORD_RESET")),
    ("the event is a password reset", leaf("event.type", value="PASSWORD_RESET")),
    ("it's a beneficiary add", leaf("event.type", value="BENEFICIARY_ADD")),
    ("this is a beneficiary add", leaf("event.type", value="BENEFICIARY_ADD")),
    ("it's a transfer", leaf("event.type", value="TRANSFER")),
    ("the event is a transfer", leaf("event.type", value="TRANSFER")),
    ("it's an MFS cash-out", leaf("event.type", value="MFS_CASHOUT")),
    ("this is an MFS cash-out", leaf("event.type", value="MFS_CASHOUT")),
    ("it's a card payment", leaf("event.type", value="CARD_TXN")),
    ("this is a card payment", leaf("event.type", value="CARD_TXN")),
    ("it's a bill payment", leaf("event.type", value="BILL_PAY")),
    ("this is a bill payment", leaf("event.type", value="BILL_PAY")),
    ("it's a salary credit", leaf("event.type", value="SALARY_CREDIT")),
    ("the event is a salary credit", leaf("event.type", value="SALARY_CREDIT")),
    ("it's an incoming remittance", leaf("event.type", value="REMITTANCE_IN")),
    ("this is a remittance", leaf("event.type", value="REMITTANCE_IN")),
    ("it's an analyst verdict", leaf("event.type", value="ANALYST_VERDICT")),
    ("it's a rules update", leaf("event.type", value="RULES_UPDATE")),
    ("it's a session start", leaf("event.type", value="SESSION_START")),
    ("it's a session end", leaf("event.type", value="SESSION_END")),
    # ---- event fields ----------------------------------------------------
    ("the amount is at least 5000", leaf("event.amount", "gte", 5000)),
    ("the money amount is more than 100", leaf("event.amount", "gt", 100)),
    ("the taka amount is 50", leaf("event.amount", value=50)),
    ('the account is "A-1"', leaf("event.account_id", value="A-1")),
    ('the customer\'s own account is "A-2"', leaf("event.account_id", value="A-2")),
    ('the customer id is "C-1"', leaf("event.customer.id", value="C-1")),
    ('the customer\'s identifier is "C-2"', leaf("event.customer.id", value="C-2")),
    ("the customer is elderly", leaf("event.customer.segment", value="ELDERLY")),
    ("the customer's segment is STUDENT", leaf("event.customer.segment", value="STUDENT")),
    ("elderly customers", leaf("event.customer.segment", value="ELDERLY")),
    ("the customer is aged 60 or more", leaf("event.customer.age_band", value="60+")),
    ("the age band is 26-35", leaf("event.customer.age_band", value="26-35")),
    ("the account has been open for 100 days", leaf("event.customer.account_age_days", value=100)),
    ("days since the account was opened is 200", leaf("event.customer.account_age_days", value=200)),
    ("days since the customer was last active is 5", leaf("event.customer.last_active_days", value=5)),
    ("the customer's last active days is 3", leaf("event.customer.last_active_days", value=3)),
    ("the average monthly outgoing amount is 30000", leaf("event.customer.avg_monthly_out", value=30000)),
    ("the customer's average monthly out is 20000", leaf("event.customer.avg_monthly_out", value=20000)),
    ('the customer\'s usual city is "Dhaka"', leaf("event.customer.home_geo", value="Dhaka")),
    ('the home district is "Rajshahi"', leaf("event.customer.home_geo", value="Rajshahi")),
    ('the place where this event was made is "Chattogram"', leaf("event.geo", value="Chattogram")),
    ('where the transaction was made is "Khulna"', leaf("event.geo", value="Khulna")),
    ('the device used is "D-1"', leaf("event.device_id", value="D-1")),
    ('the device is "D-2"', leaf("event.device_id", value="D-2")),
    ("the rail is RTGS", leaf("event.rail", value="RTGS")),
    ("sent by BEFTN", leaf("event.rail", value="BEFTN")),
    ('the memo is "Cash"', leaf("event.memo", value="Cash")),
    ('the free text on the transfer is "Bonus"', leaf("event.memo", value="Bonus")),
    ('the payee\'s account is "A-9"', leaf("event.counterparty.account_id", value="A-9")),
    ('the payee account is "X-1"', leaf("event.counterparty.account_id", value="X-1")),
    ('the payee\'s bank is "DBBL"', leaf("event.counterparty.bank", value="DBBL")),
    ('bank of the payee is "SCB"', leaf("event.counterparty.bank", value="SCB")),
    ('the payee\'s name is "Karim"', leaf("event.counterparty.name", value="Karim")),
    ('name of the payee is "Rahim"', leaf("event.counterparty.name", value="Rahim")),
    ('the date this customer first paid this payee is "2026-01-01"', leaf("event.counterparty.first_seen", value="2026-01-01")),
    ('the first seen date is "2025-12-01"', leaf("event.counterparty.first_seen", value="2025-12-01")),
    ('the MFS agent is "AG-1"', leaf("event.agent_id", value="AG-1")),
    ('the agent who paid the cash out is "AG-2"', leaf("event.agent_id", value="AG-2")),
    ('the card used is "CARD-1"', leaf("event.card_id", value="CARD-1")),
    ('the card is "CARD-2"', leaf("event.card_id", value="CARD-2")),
    ('the merchant is "M-1"', leaf("event.merchant.id", value="M-1")),
    ('the merchant id is "M-2"', leaf("event.merchant.id", value="M-2")),
    ('the merchant category is "GROCERY"', leaf("event.merchant.category", value="GROCERY")),
    ('what the merchant sells is "FUEL"', leaf("event.merchant.category", value="FUEL")),
    ('the merchant country is "BD"', leaf("event.merchant.country", value="BD")),
    ("the merchant's country is \"IN\"", leaf("event.merchant.country", value="IN")),
    ("the card was used online", leaf("event.entry_mode", value="ONLINE")),
    ("the entry mode is POS", leaf("event.entry_mode", value="POS")),
    ('the bill category is "ELECTRICITY"', leaf("event.biller_category", value="ELECTRICITY")),
    ('what kind of bill is "WATER"', leaf("event.biller_category", value="WATER")),
    ('who paid the salary is "ACME"', leaf("event.source", value="ACME")),
    ('the salary was paid by "ACME"', leaf("event.source", value="ACME")),
    ('where the incoming remittance came from is "UAE"', leaf("event.source_country", value="UAE")),
    ('the remittance came from "SA"', leaf("event.source_country", value="SA")),
    ("the login succeeded", leaf("event.success", value=True)),
    ("the login worked is false", leaf("event.success", value=False)),
    ("whether the login worked is true", leaf("event.success", value=True)),
    ('the old device is "D-1"', leaf("event.old_device_id", value="D-1")),
    ('the device before the change is "D-2"', leaf("event.old_device_id", value="D-2")),
    ('the new device is "D-3"', leaf("event.new_device_id", value="D-3")),
    ('the device after the change is "D-4"', leaf("event.new_device_id", value="D-4")),
    ('the password reset method is "SMS_OTP"', leaf("event.method", value="SMS_OTP")),
    ('how the password was reset is "CALL_CENTER"', leaf("event.method", value="CALL_CENTER")),
    ('the account saved as a payee is "A-3"', leaf("event.beneficiary.account_id", value="A-3")),
    ('the beneficiary account is "A-4"', leaf("event.beneficiary.account_id", value="A-4")),
    ("the saved payee's bank is \"DBBL\"", leaf("event.beneficiary.bank", value="DBBL")),
    ('the beneficiary bank is "SCB"', leaf("event.beneficiary.bank", value="SCB")),
    ("the saved payee's name is \"Karim\"", leaf("event.beneficiary.name", value="Karim")),
    ('the beneficiary name is "Rahim"', leaf("event.beneficiary.name", value="Rahim")),
    ("the ref seq is 3", leaf("event.ref_seq", value=3)),
    ("the seq the verdict refers to is 4", leaf("event.ref_seq", value=4)),
    ("the verdict is FRAUD", leaf("event.verdict", value="FRAUD")),
    ("the verdict is LEGIT", leaf("event.verdict", value="LEGIT")),
    # ---- built-ins -------------------------------------------------------
    ("the account balance is at least 1000", leaf("account.balance", "gte", 1000)),
    ("what the customer could still spend is less than 50", leaf("account.balance", "lt", 50)),
    ("the hour is at least 22", leaf("txn.hour", "gte", 22)),
    ("the Dhaka hour is 3", leaf("txn.hour", value=3)),
    ("the transaction was made from home", leaf("txn.geo_is_home", value=True)),
    ("it is not the case that the transaction was made from home", {"not": leaf("txn.geo_is_home", value=True)}),
    ("the amount is at least 150 percent of the customer's average monthly outgoing amount", leaf("txn.amount_pct_of_monthly_avg", "gte", 150)),
    ("the percentage of the monthly average is more than 200", leaf("txn.amount_pct_of_monthly_avg", "gt", 200)),
    ("the payee is new", leaf("counterparty.is_new", value=True)),
    ("it's a transfer to a payee this customer has never paid before", leaf("counterparty.is_new", value=True)),
    ("days since first paid this payee is 10", leaf("counterparty.first_seen_days", value=10)),
    ("how many days ago the customer first paid this payee is 20", leaf("counterparty.first_seen_days", value=20)),
    ("the payee has been confirmed as a fraudster", leaf("counterparty.confirmed_fraud", value=True)),
    ("the payee is a confirmed fraudster", leaf("counterparty.confirmed_fraud", value=True)),
    ("minutes since this payee was added as a beneficiary is 5", leaf("counterparty.mins_since_beneficiary_add", value=5)),
    ("the minutes since the customer last added this payee as a beneficiary is 10", leaf("counterparty.mins_since_beneficiary_add", value=10)),
]


@pytest.mark.parametrize("phrase,expected", PHRASINGS, ids=[p[0] for p in PHRASINGS])
def test_keyword_row_phrasing(phrase, expected):
    text = "If " + phrase + SUFFIX
    compiled = _validate_parts(parse_rule_text(text))
    assert compiled is not None, text
    assert compiled["when"] == expected
