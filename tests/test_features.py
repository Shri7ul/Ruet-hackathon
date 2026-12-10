from datetime import timedelta

import pytest

from app.common import MISSING, parse_ts
from app.features import HistoryEvent, compute_fact
from tests.helpers import bill_pay, card_txn, customer, login, mfs_cashout, transfer

BASE = parse_ts("2026-12-10T23:00:00+06:00")


class DummySession:
    def __init__(self, history=None, confirmed_fraud=None):
        self.history = history or []
        self.confirmed_fraud = confirmed_fraud or set()


def at(minutes):
    return BASE - timedelta(minutes=minutes)


def h(event, minutes):
    return HistoryEvent(event, at(minutes))


def fact(name, current, history=None, balance=0, confirmed=None):
    return compute_fact(name, current, BASE, DummySession(history or [], confirmed or set()), balance)


def assert_missing(value):
    assert value is MISSING


def test_agents_90m_distinct_and_window_edge():
    current = mfs_cashout(seq=10, ts="2026-12-10T23:00:00+06:00", agent_id="AG-4")
    history = [
        h(mfs_cashout(seq=2, agent_id="AG-1"), 90),
        h(mfs_cashout(seq=3, agent_id="AG-1"), 10),
        h(mfs_cashout(seq=4, agent_id="AG-2"), 91),
        h(mfs_cashout(seq=5, agent_id="AG-3", account_id="A-2"), 5),
    ]
    assert fact("f.agents_90m", current, history) == 2


def test_bills_20m_and_edge():
    current = bill_pay(seq=10)
    history = [
        h(bill_pay(seq=2), 20),
        h(bill_pay(seq=3), 21),
        h(bill_pay(seq=4, account_id="A-2"), 5),
    ]
    assert fact("f.bills_20m", current, history) == 1


@pytest.mark.parametrize("name,window", [
    ("f.card_30m", 30),
    ("f.card_txn_15m", 15),
    ("f.card_count_10m", 10),
    ("f.card_cnt_5m", 5),
])
def test_card_counts_and_edges(name, window):
    current = card_txn(seq=10)
    history = [
        h(card_txn(seq=2), window),
        h(card_txn(seq=3), window + 1),
        h(card_txn(seq=4, card_id="CARD-2"), 1),
    ]
    assert fact(name, current, history) == 1


def test_card_max_120m_includes_current():
    current = card_txn(seq=10, amount=500)
    history = [
        h(card_txn(seq=2, amount=1000), 120),
        h(card_txn(seq=3, amount=2000), 121),
        h(card_txn(seq=4, amount=3000, card_id="CARD-2"), 5),
    ]
    assert fact("f.card_max_120m", current, history) == 1000


def test_card_max_30m_excludes_current():
    current = card_txn(seq=10, amount=500)
    history = [
        h(card_txn(seq=2, amount=1000), 30),
        h(card_txn(seq=3, amount=2000), 31),
    ]
    assert fact("f.card_max_30m", current, history) == 1000
    assert_missing(fact("f.card_max_30m", current, []))


def test_cash_count_60m():
    current = mfs_cashout(seq=10)
    history = [
        h(mfs_cashout(seq=2), 60),
        h(mfs_cashout(seq=3), 61),
        h(mfs_cashout(seq=4, customer_block=customer(cid="C-2")), 5),
    ]
    assert fact("f.cash_count_60m", current, history) == 1


def test_cash_max_45m():
    current = mfs_cashout(seq=10, amount=100)
    history = [
        h(mfs_cashout(seq=2, amount=500), 45),
        h(mfs_cashout(seq=3, amount=900), 46),
    ]
    assert fact("f.cash_max_45m", current, history) == 500
    assert_missing(fact("f.cash_max_45m", current, []))


def test_cashouts_10m():
    current = mfs_cashout(seq=10)
    history = [h(mfs_cashout(seq=2), 10), h(mfs_cashout(seq=3), 11)]
    assert fact("f.cashouts_10m", current, history) == 1


@pytest.mark.parametrize("name,window,cur", [
    ("f.cp_senders_30m", 30, True),
    ("f.senders_15m", 15, True),
    ("f.senders_to_cp_60m", 60, True),
    ("f.payers_60m", 60, False),
])
def test_cp_sender_features(name, window, cur):
    cp = {"account_id": "X-1", "bank": "B", "name": "P", "first_seen": None}
    current = transfer(seq=10, counterparty=cp)
    history = [
        h(transfer(seq=2, counterparty=cp), window),
        h(transfer(seq=3, account_id="A-2", counterparty=cp), 10),
        h(transfer(seq=4, account_id="A-3", counterparty=cp), window + 1),
        h(transfer(seq=5, counterparty={"account_id": "X-2", "bank": "B", "name": "Q", "first_seen": None}), 5),
    ]
    expected = 2 if cur else 2
    assert fact(name, current, history) == expected


def test_cust_amt_60m_skips_events_without_amount():
    current = login(seq=10)
    history = [
        h(transfer(seq=2, amount=100), 60),
        h(login(seq=3), 10),
        h(transfer(seq=4, amount=200, customer_block=customer(cid="C-2")), 5),
        h(transfer(seq=5, amount=300), 61),
    ]
    assert fact("f.cust_amt_60m", current, history) == 100


def test_dev_big_60m():
    current = transfer(seq=10, amount=5000)
    cash = mfs_cashout(seq=4, amount=20000)
    cash["device_id"] = "D-1"  # extra field: the feature counts MFS cash-outs by device
    history = [
        h(transfer(seq=2, amount=10000), 60),
        h(transfer(seq=3, amount=9999), 10),
        h(cash, 10),
        h(transfer(seq=5, amount=30000, device_id="D-2"), 5),
        h(transfer(seq=6, amount=30000), 61),
    ]
    assert fact("f.dev_big_60m", current, history) == 2


def test_dev_fail_30m():
    current = login(seq=10)
    history = [
        h(login(seq=2, success=False), 30),
        h(login(seq=3, success=True), 10),
        h(login(seq=4, success=False, device_id="D-2"), 5),
    ]
    assert fact("f.dev_fail_30m", current, history) == 1


def test_dev_people_60m():
    current = transfer(seq=10)
    history = [
        h(login(seq=2, customer_block=customer(cid="C-1")), 10),
        h(transfer(seq=3, customer_block=customer(cid="C-2")), 10),
        h(login(seq=4, customer_block=customer(cid="C-3"), device_id="D-2"), 5),
        h(login(seq=5, customer_block=customer(cid="C-4")), 61),
    ]
    assert fact("f.dev_people_60m", current, history) == 2


def test_devices_60m():
    current = login(seq=10)
    history = [
        h(login(seq=2, device_id="D-1"), 10),
        h(login(seq=3, device_id="D-2"), 10),
        h(login(seq=4, device_id="D-3", customer_block=customer(cid="C-2")), 5),
        h(login(seq=5, device_id="D-4"), 61),
    ]
    assert fact("f.devices_60m", current, history) == 2


@pytest.mark.parametrize("name,window", [
    ("f.failed_25m", 25),
    ("f.failed_logins_20m", 20),
    ("f.failed_logins_30m", 30),
    ("f.failed_logins_45m", 45),
    ("f.failed_logins_60m", 60),
])
def test_failed_login_windows(name, window):
    current = login(seq=10)
    history = [
        h(login(seq=2, success=False), window),
        h(login(seq=3, success=False), window + 1),
        h(login(seq=4, success=True), 5),
        h(login(seq=5, success=False, customer_block=customer(cid="C-2")), 5),
    ]
    assert fact(name, current, history) == 1


@pytest.mark.parametrize("name,window", [
    ("f.out_count_10m", 10),
    ("f.out_count_15m", 15),
    ("f.out_count_20m", 20),
    ("f.out_count_25m", 25),
    ("f.out_count_30m", 30),
    ("f.out_cnt_60m", 60),
])
def test_out_count_windows(name, window):
    current = transfer(seq=10)
    history = [
        h(transfer(seq=2), window),
        h(transfer(seq=3), window + 1),
        h(transfer(seq=4, account_id="A-2"), 5),
        h(login(seq=5), 5),
    ]
    assert fact(name, current, history) == 1


@pytest.mark.parametrize("name,window", [
    ("f.out_sum_15m", 15),
    ("f.out_sum_30m", 30),
    ("f.out_sum_60m", 60),
    ("f.out_sum_90m", 90),
])
def test_out_sum_windows(name, window):
    current = transfer(seq=10, amount=100)
    history = [
        h(transfer(seq=2, amount=500), window),
        h(transfer(seq=3, amount=700), window + 1),
        h(transfer(seq=4, amount=900, account_id="A-2"), 5),
        h(login(seq=5), 5),
    ]
    assert fact(name, current, history) == 500


def test_out_sum_30m_inc_includes_current():
    current = transfer(seq=10, amount=100)
    history = [h(transfer(seq=2, amount=500), 30), h(transfer(seq=3, amount=700), 31)]
    assert fact("f.out_sum_30m_inc", current, history) == 600


def test_out_new_sum_90m():
    current = transfer(seq=10)
    history = [
        h(transfer(seq=2, amount=500), 90),
        h(transfer(seq=3, amount=700, counterparty={"account_id": "X-2", "bank": "B", "name": "N", "first_seen": "2026-01-01"}), 5),
        h(transfer(seq=4, amount=900), 91),
        h(transfer(seq=5, amount=1000, account_id="A-2"), 5),
    ]
    assert fact("f.out_new_sum_90m", current, history) == 500


def test_small_card_10m():
    current = card_txn(seq=10)
    history = [
        h(card_txn(seq=2, amount=100), 10),
        h(card_txn(seq=3, amount=101), 10),
        h(card_txn(seq=4, amount=50, card_id="CARD-2"), 5),
    ]
    assert fact("f.small_card_10m", current, history) == 1


def test_tr_max_60m():
    current = transfer(seq=10)
    history = [
        h(transfer(seq=2, amount=500), 60),
        h(transfer(seq=3, amount=900), 61),
        h(transfer(seq=4, amount=1000, account_id="A-2"), 5),
    ]
    assert fact("f.tr_max_60m", current, history) == 500
    assert_missing(fact("f.tr_max_60m", current, []))


def test_last_memo_and_missing_latest_memo():
    current = transfer(seq=10)
    history = [
        h(transfer(seq=2, memo="first"), 10),
        h(transfer(seq=3, memo="second"), 5),
    ]
    assert fact("f.last_memo", current, history) == "second"

    history.append(h(transfer(seq=4, memo=None), 1))
    assert_missing(fact("f.last_memo", current, history))
    assert_missing(fact("f.last_memo", current, []))


def test_last_out_memo():
    current = transfer(seq=10)
    history = [
        h(transfer(seq=2, memo="transfer"), 10),
        h(mfs_cashout(seq=3, memo="cash"), 5),
    ]
    assert fact("f.last_out_memo", current, history) == "cash"


def test_last_reset_method_and_new_device():
    current = login(seq=10)
    reset = {
        "session_id": "S-1", "seq": 2, "type": "PASSWORD_RESET", "ts": "2026-12-10T22:50:00+06:00",
        "customer": customer(), "device_id": "D-1", "method": "SMS_OTP",
    }
    change = {
        "session_id": "S-1", "seq": 3, "type": "DEVICE_CHANGE", "ts": "2026-12-10T22:55:00+06:00",
        "customer": customer(), "old_device_id": "D-1", "new_device_id": "D-9",
    }
    history = [h(reset, 10), h(change, 5)]
    assert fact("f.last_reset_method", current, history) == "SMS_OTP"
    assert fact("f.new_device", current, history) == "D-9"


def test_mins_since_features():
    current = transfer(seq=10)
    sim = {"session_id": "S-1", "seq": 2, "type": "SIM_SWAP", "ts": "2026-12-10T22:00:00+06:00", "customer": customer()}
    change = {"session_id": "S-1", "seq": 3, "type": "DEVICE_CHANGE", "ts": "2026-12-10T22:30:00+06:00", "customer": customer(), "old_device_id": "D-1", "new_device_id": "D-2"}
    reset = {"session_id": "S-1", "seq": 4, "type": "PASSWORD_RESET", "ts": "2026-12-10T22:15:00+06:00", "customer": customer(), "device_id": "D-1", "method": "SMS_OTP"}
    history = [
        h(sim, 60),
        h(change, 30),
        h(reset, 45),
        h(login(seq=5, success=False), 10),
        h(login(seq=6, success=True), 20),
        h(transfer(seq=7), 5),
    ]
    assert fact("f.mins_since_sim_swap", current, history) == 60
    assert fact("f.mins_since_device_change", current, history) == 30
    assert fact("f.mins_since_reset", current, history) == 45
    assert fact("f.mins_since_fail", current, history) == 10
    assert fact("f.mins_since_login", current, history) == 20
    assert fact("f.mins_since_out", current, history) == 5
    assert_missing(fact("f.mins_since_sim_swap", current, []))


def test_missing_key_rule_for_counts_and_values():
    # A LOGIN has no card_id or account_id, so card/account features are missing,
    # even for count features that otherwise default to 0.
    current = login(seq=10)
    assert_missing(fact("f.card_30m", current, []))
    assert_missing(fact("f.out_count_10m", current, []))
    assert_missing(fact("f.tr_max_60m", current, []))
    assert_missing(fact("f.agents_90m", current, []))


def test_builtins_balance_hour_geo_and_pct():
    current = transfer(seq=10, amount=5000)
    assert fact("account.balance", current, balance=12345) == 12345
    assert fact("txn.hour", current) == 23
    assert fact("txn.geo_is_home", current) is True
    other = transfer(seq=10, geo="Chattogram")
    assert fact("txn.geo_is_home", other) is False
    no_geo = card_txn(seq=10)
    assert_missing(fact("txn.geo_is_home", no_geo))
    assert fact("txn.amount_pct_of_monthly_avg", current) == 16
    zero_avg = transfer(seq=10, amount=5000, customer_block=customer(avg_monthly_out=0))
    assert fact("txn.amount_pct_of_monthly_avg", zero_avg) == 500000


def test_builtins_counterparty():
    cp_new = {"account_id": "X-1", "bank": "B", "name": "P", "first_seen": None}
    current = transfer(seq=10, counterparty=cp_new)
    assert fact("counterparty.is_new", current) is True
    assert_missing(fact("counterparty.first_seen_days", current))
    assert fact("counterparty.confirmed_fraud", current, confirmed={"X-1"}) is True
    assert fact("counterparty.confirmed_fraud", current) is False

    cp_old = {"account_id": "X-2", "bank": "B", "name": "Q", "first_seen": "2026-11-30"}
    old = transfer(seq=10, counterparty=cp_old)
    assert fact("counterparty.is_new", old) is False
    assert fact("counterparty.first_seen_days", old) == 10

    assert_missing(fact("counterparty.is_new", login(seq=10)))
    assert_missing(fact("counterparty.confirmed_fraud", login(seq=10)))


def test_mins_since_beneficiary_add():
    cp = {"account_id": "X-1", "bank": "B", "name": "P", "first_seen": None}
    current = transfer(seq=10, counterparty=cp)
    add = {
        "session_id": "S-1", "seq": 2, "type": "BENEFICIARY_ADD", "ts": "2026-12-10T22:45:00+06:00",
        "customer": customer(), "beneficiary": {"account_id": "X-1", "bank": "B", "name": "P"},
    }
    other = {
        "session_id": "S-1", "seq": 3, "type": "BENEFICIARY_ADD", "ts": "2026-12-10T22:55:00+06:00",
        "customer": customer(cid="C-2"), "beneficiary": {"account_id": "X-1", "bank": "B", "name": "P"},
    }
    assert fact("counterparty.mins_since_beneficiary_add", current, [h(add, 15), h(other, 5)]) == 15
    assert_missing(fact("counterparty.mins_since_beneficiary_add", current, []))
