"""Per-session ordering, idempotency, ledger, holds and freezes."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from .common import MISSING, parse_ts, payload_hash
from .compiler import compile_ruleset
from .engine import CompiledRuleset, aggregate, evaluate, freeze_actions
from .features import HistoryEvent, compute_fact

ACK_BODY = {
    "decision": "ACK",
    "reason_codes": ["NONE"],
    "matched_rules": [],
    "actions": [],
}

NON_MONEY = {
    "ANALYST_VERDICT",
    "BENEFICIARY_ADD",
    "DEVICE_CHANGE",
    "LOGIN",
    "PASSWORD_RESET",
    "RULES_UPDATE",
    "SESSION_END",
    "SESSION_START",
    "SIM_SWAP",
}
MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}


@dataclass
class Account:
    account_id: str
    customer_id: str
    balance: int
    frozen: bool = False


@dataclass
class StoredResult:
    status: int
    body: dict
    hash: str


@dataclass
class BufferEntry:
    event: dict
    hash: str
    future: asyncio.Future
    buffered_at: float
    compile_task: asyncio.Task | None = None


@dataclass
class HoldRecord:
    seq: int
    account_id: str
    amount: int
    event_type: str
    rail: str | None = None
    counterparty_account_id: str | None = None
    open: bool = True


@dataclass
class Session:
    session_id: str
    config: dict
    accounts: dict[str, Account] = field(init=False)
    next_seq: int = 2
    results: dict[int, StoredResult] = field(default_factory=dict)
    buffer: dict[int, BufferEntry] = field(default_factory=dict)
    given_up: set[int] = field(default_factory=set)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    history: list[HistoryEvent] = field(default_factory=list)
    processed: dict[int, dict] = field(default_factory=dict)
    ruleset: CompiledRuleset | None = None
    raw_default: dict = field(init=False)
    hold_usage: dict[tuple[int, int, int, int], int] = field(default_factory=dict)
    holds: dict[int, HoldRecord] = field(default_factory=dict)
    confirmed_fraud: set[str] = field(default_factory=set)
    gap_task: asyncio.Task | None = None
    start_future: asyncio.Future | None = None
    gap_timeout: float = 1.5
    hold_capacity: int = 0

    def __post_init__(self) -> None:
        self.accounts = {
            account["account_id"]: Account(
                account_id=account["account_id"],
                customer_id=account["customer_id"],
                balance=account["balance"],
            )
            for account in self.config.get("accounts", [])
        }
        self.raw_default = self.config.get("rules", {}).get("default", {"decision": "APPROVE", "reason": "NONE"})
        self.gap_timeout = max(0.0, self.config.get("gap_timeout_ms", 1500) / 1000.0)
        self.hold_capacity = int(self.config.get("hold_capacity_per_hour", 0))

    # -- SESSION_START ------------------------------------------------------

    async def start(self, event: dict, phash: str) -> tuple[int, dict]:
        loop = asyncio.get_running_loop()
        self.start_future = loop.create_future()
        compiled = await compile_ruleset(event["config"]["rules"])
        if compiled is None:
            status, body = 422, {"error": "COMPILATION_FAILED"}
        else:
            self.ruleset = compiled
            status, body = 200, dict(ACK_BODY)

        seq = event["seq"]
        async with self.lock:
            self.results[seq] = StoredResult(status, body, phash)
            self.processed[seq] = event
            self.next_seq = seq + 1
            self.history.append(HistoryEvent(event, parse_ts(event["ts"])))
            if not self.start_future.done():
                self.start_future.set_result(None)
        return status, body

    # -- public dispatch ----------------------------------------------------

    async def handle(self, event: dict, phash: str) -> tuple[int, dict]:
        if self.start_future is not None and not self.start_future.done():
            await asyncio.shield(self.start_future)

        seq = event["seq"]
        wait_future: asyncio.Future | None = None
        async with self.lock:
            stored = self.results.get(seq)
            if stored is not None:
                if stored.hash != phash:
                    return 409, {"error": "PAYLOAD_MISMATCH"}
                return stored.status, stored.body

            entry = self.buffer.get(seq)
            if entry is not None:
                if entry.hash != phash:
                    return 409, {"error": "PAYLOAD_MISMATCH"}
                wait_future = entry.future
            elif seq < self.next_seq:
                return 409, {"error": "STALE_SEQ"}
            elif seq == self.next_seq:
                compile_task = self._maybe_start_compile(event)
                status, body = await self._process_one_locked(event, phash, compile_task)
                await self._drain_locked()
                return status, body
            else:
                compile_task = self._maybe_start_compile(event)
                loop = asyncio.get_running_loop()
                entry = BufferEntry(
                    event=event,
                    hash=phash,
                    future=loop.create_future(),
                    buffered_at=time.monotonic(),
                    compile_task=compile_task,
                )
                self.buffer[seq] = entry
                self._reschedule_gap_timer_locked()
                wait_future = entry.future

        assert wait_future is not None
        try:
            status, body = await asyncio.wait_for(asyncio.shield(wait_future), timeout=7.5)
        except asyncio.TimeoutError:  # pragma: no cover - gap timer should win
            return 500, {"error": "TIMEOUT"}
        return status, body

    def _maybe_start_compile(self, event: dict) -> asyncio.Task | None:
        if event["type"] == "RULES_UPDATE":
            return asyncio.create_task(compile_ruleset(event["rules"]))
        return None

    # -- ordering -----------------------------------------------------------

    async def _process_one_locked(
        self, event: dict, phash: str, compile_task: asyncio.Task | None = None
    ) -> tuple[int, dict]:
        seq = event["seq"]
        status, body = await self._compute(event, compile_task)
        self.results[seq] = StoredResult(status, body, phash)
        self.processed[seq] = event
        self.next_seq = seq + 1
        self.history.append(HistoryEvent(event, parse_ts(event["ts"])))
        return status, body

    async def _drain_locked(self) -> None:
        while self.next_seq in self.buffer:
            entry = self.buffer.pop(self.next_seq)
            status, body = await self._process_one_locked(
                entry.event, entry.hash, entry.compile_task
            )
            if not entry.future.done():
                entry.future.set_result((status, body))
        self._reschedule_gap_timer_locked()

    def _reschedule_gap_timer_locked(self) -> None:
        current = asyncio.current_task()
        if self.gap_task is not None and self.gap_task is not current and not self.gap_task.done():
            self.gap_task.cancel()
        self.gap_task = None
        if not self.buffer:
            return
        oldest_seq = min(self.buffer)
        entry = self.buffer[oldest_seq]
        deadline = entry.buffered_at + self.gap_timeout
        delay = max(0.0, deadline - time.monotonic())
        self.gap_task = asyncio.create_task(self._gap_timer(delay))

    async def _gap_timer(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        async with self.lock:
            if not self.buffer:
                return
            smallest = min(self.buffer)
            while self.next_seq < smallest:
                self.given_up.add(self.next_seq)
                self.next_seq += 1
            await self._drain_locked()

    # -- event computation --------------------------------------------------

    async def _compute(self, event: dict, compile_task: asyncio.Task | None = None) -> tuple[int, dict]:
        event_type = event["type"]
        if event_type == "RULES_UPDATE":
            if compile_task is None:
                compile_task = asyncio.create_task(compile_ruleset(event["rules"]))
            compiled = await compile_task
            if compiled is None:
                return 422, {"error": "COMPILATION_FAILED"}
            self.ruleset = compiled
            return 200, dict(ACK_BODY)
        if event_type == "ANALYST_VERDICT":
            self._apply_verdict(event)
            return 200, dict(ACK_BODY)
        if event_type in NON_MONEY:
            return 200, dict(ACK_BODY)
        if event_type in MONEY_IN:
            return 200, self._money_in(event)
        if event_type in MONEY_OUT:
            return 200, self._money_out(event)
        return 200, dict(ACK_BODY)  # pragma: no cover

    # -- money in -----------------------------------------------------------

    def _money_in(self, event: dict) -> dict:
        account = self.accounts[event["account_id"]]
        amount = event["amount"]
        account.balance += amount
        return {
            "decision": "APPROVE",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
            "balance_after": account.balance,
            "explanation": (
                f"APPROVE; {event['type']} of {amount} credited to {account.account_id}."
            ),
        }

    # -- money out ----------------------------------------------------------

    def _money_out(self, event: dict) -> dict:
        account_id = event["account_id"]
        amount = event["amount"]
        account = self.accounts[account_id]

        if account.frozen:
            return {
                "decision": "DECLINE",
                "reason_codes": ["ACCOUNT_FROZEN"],
                "matched_rules": [],
                "actions": [],
                "balance_after": account.balance,
                "explanation": f"DECLINE (ACCOUNT_FROZEN); account {account_id} is frozen.",
            }

        if account.balance < amount:
            return {
                "decision": "DECLINE",
                "reason_codes": ["INSUFFICIENT_FUNDS"],
                "matched_rules": [],
                "actions": [],
                "balance_after": account.balance,
                "explanation": (
                    f"DECLINE (INSUFFICIENT_FUNDS); available balance {account.balance} "
                    f"is less than {amount}."
                ),
            }

        ts = parse_ts(event["ts"])
        balance_before = account.balance
        ruleset = self.ruleset

        if ruleset is None:
            decision = self.raw_default.get("decision", "APPROVE")
            reasons = [self.raw_default.get("reason", "NONE")]
            matched_ids: list[str] = []
            matches = []
            response_facts: dict[str, Any] = {}
        else:
            raw_facts: dict[str, Any] = {}
            for name in ruleset.all_facts:
                raw_facts[name] = compute_fact(name, event, ts, self, balance_before)
            matches = evaluate(ruleset, event, raw_facts)
            decision, reasons, matched_ids = aggregate(
                matches, ruleset.default_decision, ruleset.default_reason
            )
            response_facts = {
                name: (None if value is MISSING else value)
                for name, value in raw_facts.items()
            }

        capacity_exceeded = False
        hour_key = (ts.year, ts.month, ts.day, ts.hour)
        if decision == "HOLD":
            used = self.hold_usage.get(hour_key, 0)
            if used >= self.hold_capacity:
                decision = "APPROVE"
                reasons = ["HOLD_CAPACITY_EXCEEDED"]
                capacity_exceeded = True
            else:
                self.hold_usage[hour_key] = used + 1

        actions = freeze_actions(matches, decision, account_id)
        if actions:
            account.frozen = True

        if decision == "APPROVE":
            account.balance -= amount
            if event["type"] == "TRANSFER" and event.get("rail") == "INTERNAL":
                receiver_id = event["counterparty"]["account_id"]
                receiver = self.accounts.get(receiver_id)
                if receiver is not None:
                    receiver.balance += amount
        elif decision == "HOLD":
            account.balance -= amount
            self.holds[event["seq"]] = HoldRecord(
                seq=event["seq"],
                account_id=account_id,
                amount=amount,
                event_type=event["type"],
                rail=event.get("rail"),
                counterparty_account_id=(
                    event.get("counterparty", {}).get("account_id")
                    if isinstance(event.get("counterparty"), dict)
                    else None
                ),
            )

        explanation = self._explain(
            decision, reasons, matched_ids, response_facts, capacity_exceeded, ruleset
        )
        return {
            "decision": decision,
            "reason_codes": reasons,
            "matched_rules": matched_ids,
            "actions": actions,
            "balance_after": account.balance,
            "facts": response_facts,
            "explanation": explanation,
        }

    @staticmethod
    def _fmt_fact(value: Any) -> str:
        if value is None:
            return "null"
        if value is True:
            return "true"
        if value is False:
            return "false"
        return str(value)

    def _explain(
        self,
        decision: str,
        reasons: list[str],
        matched_ids: list[str],
        facts: dict[str, Any],
        capacity_exceeded: bool,
        ruleset: CompiledRuleset | None,
    ) -> str:
        fact_text = ", ".join(f"{name}={self._fmt_fact(value)}" for name, value in facts.items())
        if capacity_exceeded:
            base = "APPROVE (HOLD_CAPACITY_EXCEEDED); this hour's hold capacity is used up"
            if matched_ids:
                base += f"; matched: {', '.join(matched_ids)}"
            if fact_text:
                base += f"; facts: {fact_text}"
            return base + "."
        if matched_ids:
            base = f"{decision} by {', '.join(matched_ids)} ({', '.join(reasons)})"
        elif ruleset is not None:
            base = f"{decision} by default ({', '.join(reasons)})"
        else:
            base = f"{decision} by default ({', '.join(reasons)})"
        if fact_text:
            base += f"; facts: {fact_text}"
        return base + "."

    # -- analyst verdict ----------------------------------------------------

    def _apply_verdict(self, event: dict) -> None:
        ref_seq = event["ref_seq"]
        verdict = event["verdict"]

        if verdict == "FRAUD":
            original = self.processed.get(ref_seq)
            stored = self.results.get(ref_seq)
            if (
                original is not None
                and stored is not None
                and stored.status == 200
                and original.get("type") == "TRANSFER"
            ):
                cp = original.get("counterparty")
                if isinstance(cp, dict) and isinstance(cp.get("account_id"), str):
                    self.confirmed_fraud.add(cp["account_id"])

        hold = self.holds.get(ref_seq)
        if hold is None or not hold.open:
            return
        stored = self.results.get(ref_seq)
        if stored is None or stored.body.get("decision") != "HOLD":
            hold.open = False
            return

        if verdict == "FRAUD":
            self.accounts[hold.account_id].balance += hold.amount
            hold.open = False
        elif verdict == "LEGIT":
            hold.open = False
            if hold.event_type == "TRANSFER" and hold.rail == "INTERNAL":
                receiver = self.accounts.get(hold.counterparty_account_id or "")
                if receiver is not None:
                    receiver.balance += hold.amount


def create_session(session_id: str, event: dict) -> Session:
    return Session(session_id=session_id, config=event["config"])


def event_hash(event: dict) -> str:
    return payload_hash(event)
