import asyncio
import copy
import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from compiler import CompilationError, RuleCompiler
from constants import MONEY_IN_TYPES, MONEY_OUT_TYPES
from evaluator import enabled_rule_fact_names, evaluate_ruleset
from features import compute_facts


Response = Tuple[int, Dict[str, Any]]


@dataclass
class CachedResponse:
    canonical_json: str
    status: int
    body: Dict[str, Any]


@dataclass
class Hold:
    account_id: str
    amount: int
    receiver_id: Optional[str]
    open: bool = True


@dataclass
class SessionState:
    session_id: str
    config: Dict[str, Any]
    balances: Dict[str, int]
    customer_accounts: Dict[str, str]
    ruleset: Dict[str, Any]
    condition: asyncio.Condition = field(init=False)
    next_seq: int = 1
    completed: Dict[int, CachedResponse] = field(default_factory=dict)
    in_flight: Dict[int, Tuple[str, asyncio.Future]] = field(default_factory=dict)
    waiting_sequences: Set[int] = field(default_factory=set)
    gap_started_at: Optional[float] = None
    history: List[Dict[str, Any]] = field(default_factory=list)
    frozen_accounts: Set[str] = field(default_factory=set)
    confirmed_fraud_payees: Set[str] = field(default_factory=set)
    holds: Dict[int, Hold] = field(default_factory=dict)
    hold_counts: Dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.condition = asyncio.Condition()


class NightWatchEngine:
    def __init__(self, compiler: Optional[RuleCompiler] = None) -> None:
        self.compiler = compiler or RuleCompiler()
        self.sessions: Dict[str, SessionState] = {}
        self._sessions_lock = asyncio.Lock()

    async def decide(self, event: Dict[str, Any]) -> Response:
        state, state_error = await self._state_for(event)
        if state_error is not None:
            return state_error
        if state is None:
            raise RuntimeError("session lookup returned neither state nor error")

        sequence = event["seq"]
        canonical = json.dumps(
            event,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        current_loop = asyncio.get_running_loop()
        reserved_future: Optional[asyncio.Future] = None
        duplicate_future: Optional[asyncio.Future] = None

        while reserved_future is None and duplicate_future is None:
            async with state.condition:
                cached = state.completed.get(sequence)
                if cached is not None:
                    if cached.canonical_json != canonical:
                        return 409, {"error": "PAYLOAD_MISMATCH"}
                    return cached.status, copy.deepcopy(cached.body)

                active = state.in_flight.get(sequence)
                if active is not None:
                    if active[0] != canonical:
                        return 409, {"error": "PAYLOAD_MISMATCH"}
                    duplicate_future = active[1]
                    break

                if sequence < state.next_seq:
                    return 409, {"error": "STALE_SEQ"}

                validation_error = self._validate_against_session(event, state)
                if validation_error is not None:
                    return validation_error

                if sequence > state.next_seq:
                    state.waiting_sequences.add(sequence)
                    if state.gap_started_at is None:
                        state.gap_started_at = time.monotonic()
                    gap_timeout = state.config["gap_timeout_ms"] / 1000.0
                    remaining = max(
                        0.0,
                        state.gap_started_at + gap_timeout - time.monotonic(),
                    )
                    try:
                        await asyncio.wait_for(
                            state.condition.wait(), timeout=remaining
                        )
                    except asyncio.TimeoutError:
                        if (
                            state.waiting_sequences
                            and sequence == min(state.waiting_sequences)
                        ):
                            state.next_seq = sequence
                            state.gap_started_at = None
                            state.condition.notify_all()
                    except asyncio.CancelledError:
                        state.waiting_sequences.discard(sequence)
                        if not state.waiting_sequences:
                            state.gap_started_at = None
                        state.condition.notify_all()
                        raise
                    continue

                state.waiting_sequences.discard(sequence)
                reserved_future = current_loop.create_future()
                state.in_flight[sequence] = (canonical, reserved_future)

        if duplicate_future is not None:
            return await asyncio.shield(duplicate_future)
        if reserved_future is None:
            raise RuntimeError("sequence reservation failed")

        committed = False
        try:
            prepared_ruleset = None
            compilation_failed = False
            if event["type"] == "SESSION_START":
                try:
                    prepared_ruleset = await self.compiler.compile_ruleset(
                        event["config"]["rules"]
                    )
                except CompilationError:
                    compilation_failed = True
            elif event["type"] == "RULES_UPDATE":
                try:
                    prepared_ruleset = await self.compiler.compile_ruleset(
                        event["rules"]
                    )
                except CompilationError:
                    compilation_failed = True

            async with state.condition:
                if compilation_failed:
                    status, body = 422, {"error": "COMPILATION_FAILED"}
                    if event["type"] == "SESSION_START":
                        state.ruleset = {
                            "version": event["config"]["rules"]["version"],
                            "default": copy.deepcopy(
                                event["config"]["rules"]["default"]
                            ),
                            "rules": [],
                        }
                else:
                    if prepared_ruleset is not None:
                        state.ruleset = prepared_ruleset
                    status, body = self._process_event(event, state)

                state.history.append(copy.deepcopy(event))
                state.completed[sequence] = CachedResponse(
                    canonical, status, copy.deepcopy(body)
                )
                state.in_flight.pop(sequence, None)
                state.next_seq = sequence + 1
                state.gap_started_at = None
                state.condition.notify_all()
                reserved_future.set_result((status, copy.deepcopy(body)))
                committed = True
                return status, body
        finally:
            if not committed:
                async with state.condition:
                    current = state.in_flight.get(sequence)
                    if current is not None and current[1] is reserved_future:
                        state.in_flight.pop(sequence, None)
                        if not reserved_future.done():
                            reserved_future.cancel()
                        state.condition.notify_all()

    async def _state_for(
        self, event: Dict[str, Any]
    ) -> Tuple[Optional[SessionState], Optional[Response]]:
        session_id = event["session_id"]
        async with self._sessions_lock:
            state = self.sessions.get(session_id)
            if event["type"] == "SESSION_START":
                if state is None:
                    if event["seq"] != 1:
                        return None, (400, {"error": "INVALID_FIELD"})
                    config = copy.deepcopy(event["config"])
                    balances = {
                        account["account_id"]: account["balance"]
                        for account in config["accounts"]
                    }
                    customer_accounts = {
                        account["account_id"]: account["customer_id"]
                        for account in config["accounts"]
                    }
                    state = SessionState(
                        session_id=session_id,
                        config=config,
                        balances=balances,
                        customer_accounts=customer_accounts,
                        ruleset={
                            "version": config["rules"]["version"],
                            "default": copy.deepcopy(config["rules"]["default"]),
                            "rules": [],
                        },
                    )
                    self.sessions[session_id] = state
            elif state is None:
                return None, (400, {"error": "UNKNOWN_SESSION"})
        return state, None

    def _validate_against_session(
        self, event: Dict[str, Any], state: SessionState
    ) -> Optional[Response]:
        event_type = event["type"]
        if event_type in MONEY_IN_TYPES | MONEY_OUT_TYPES:
            account_id = event["account_id"]
            if account_id not in state.balances:
                return 400, {"error": "UNKNOWN_ACCOUNT"}
            customer_id = event["customer"]["id"]
            if state.customer_accounts[account_id] != customer_id:
                return 400, {"error": "INVALID_FIELD"}
            if (
                event_type == "TRANSFER"
                and event["rail"] == "INTERNAL"
                and event["counterparty"]["account_id"] not in state.balances
            ):
                return 400, {"error": "UNKNOWN_ACCOUNT"}
            if (
                event_type == "TRANSFER"
                and event["rail"] == "INTERNAL"
                and event["counterparty"]["account_id"] == account_id
            ):
                return 400, {"error": "INVALID_FIELD"}

        if state.history:
            previous_time = datetime.fromisoformat(state.history[-1]["ts"])
            if datetime.fromisoformat(event["ts"]) <= previous_time:
                return 400, {"error": "INVALID_FIELD"}
        return None

    def _process_event(
        self, event: Dict[str, Any], state: SessionState
    ) -> Response:
        event_type = event["type"]
        if event_type in MONEY_IN_TYPES:
            account_id = event["account_id"]
            state.balances[account_id] += event["amount"]
            return 200, self._money_response(
                decision="APPROVE",
                reason_codes=["NONE"],
                matched_rules=[],
                actions=[],
                balance_after=state.balances[account_id],
                explanation="Approved: incoming funds were credited.",
            )

        if event_type in MONEY_OUT_TYPES:
            return 200, self._money_out(event, state)

        if event_type == "ANALYST_VERDICT":
            self._apply_analyst_verdict(event, state)
        return 200, {
            "decision": "ACK",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
        }

    def _money_out(
        self, event: Dict[str, Any], state: SessionState
    ) -> Dict[str, Any]:
        event_type = event["type"]
        account_id = event["account_id"]
        balance = state.balances[account_id]
        if account_id in state.frozen_accounts:
            return self._money_response(
                "DECLINE",
                ["ACCOUNT_FROZEN"],
                [],
                [],
                balance,
                "Declined: the source account is frozen for this night.",
            )
        if balance < event["amount"]:
            return self._money_response(
                "DECLINE",
                ["INSUFFICIENT_FUNDS"],
                [],
                [],
                balance,
                "Declined: available balance is insufficient.",
            )

        enabled_rules = state.ruleset["rules"]
        requested = enabled_rule_fact_names(enabled_rules)
        facts = compute_facts(
            event,
            state.history,
            state.balances,
            state.confirmed_fraud_payees,
            requested,
        )
        decision, reason_codes, matched, freeze_rules = evaluate_ruleset(
            state.ruleset, event, facts
        )
        if decision == "HOLD":
            hour_key = datetime.fromisoformat(event["ts"]).strftime(
                "%Y-%m-%dT%H"
            )
            holds_this_hour = state.hold_counts.get(hour_key, 0)
            if holds_this_hour >= state.config["hold_capacity_per_hour"]:
                decision = "APPROVE"
                reason_codes = ["HOLD_CAPACITY_EXCEEDED"]
            else:
                state.hold_counts[hour_key] = holds_this_hour + 1

        actions: List[Dict[str, str]] = []
        if decision == "DECLINE" and freeze_rules:
            actions = [{"type": "FREEZE", "account_id": account_id}]
            state.frozen_accounts.add(account_id)

        amount = event["amount"]
        receiver_id = None
        if event_type == "TRANSFER" and event["rail"] == "INTERNAL":
            receiver_id = event["counterparty"]["account_id"]
        if decision in {"APPROVE", "HOLD"}:
            state.balances[account_id] -= amount
            if decision == "APPROVE" and receiver_id is not None:
                state.balances[receiver_id] += amount
            elif decision == "HOLD":
                state.holds[event["seq"]] = Hold(
                    account_id, amount, receiver_id
                )

        if matched:
            explanation = "Decision {}: matching rules {}.".format(
                decision, ", ".join(matched)
            )
        else:
            explanation = "Decision {}: no enabled rule matched.".format(
                decision
            )
        if reason_codes != ["NONE"]:
            explanation += " Reasons: {}.".format(", ".join(reason_codes))
        return self._money_response(
            decision,
            reason_codes,
            matched,
            actions,
            state.balances[account_id],
            explanation,
            facts=facts,
        )

    def _apply_analyst_verdict(
        self, event: Dict[str, Any], state: SessionState
    ) -> None:
        referenced = next(
            (
                previous
                for previous in state.history
                if previous["seq"] == event["ref_seq"]
            ),
            None,
        )
        if (
            event["verdict"] == "FRAUD"
            and referenced is not None
            and referenced["type"] == "TRANSFER"
        ):
            payee_id = referenced["counterparty"]["account_id"]
            state.confirmed_fraud_payees.add(payee_id)

        hold = state.holds.get(event["ref_seq"])
        if hold is None or not hold.open:
            return
        if event["verdict"] == "FRAUD":
            state.balances[hold.account_id] += hold.amount
            hold.open = False
            return
        if hold.receiver_id is not None:
            state.balances[hold.receiver_id] += hold.amount
        hold.open = False

    @staticmethod
    def _money_response(
        decision: str,
        reason_codes: List[str],
        matched_rules: List[str],
        actions: List[Dict[str, str]],
        balance_after: int,
        explanation: str,
        facts: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "decision": decision,
            "reason_codes": reason_codes,
            "matched_rules": matched_rules,
            "actions": actions,
            "balance_after": balance_after,
            "explanation": explanation,
        }
        if facts is not None:
            body["facts"] = facts
        return body
