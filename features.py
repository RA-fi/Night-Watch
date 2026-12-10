import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Set

from constants import BUILTIN_FACTS, FEATURES, MONEY_OUT_TYPES, FeatureSpec


DHAKA = timezone(timedelta(hours=6))
MISSING = object()


def _value_at(document: Dict[str, Any], dotted_path: str) -> Any:
    value: Any = document
    for part in dotted_path.split("."):
        if not isinstance(value, dict) or part not in value:
            return MISSING
        value = value[part]
    return value


def _typed_json_key(value: Any) -> str:
    return "{}:{}".format(type(value).__name__, json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ))


def _same_json_value(left: Any, right: Any) -> bool:
    return type(left) is type(right) and left == right


def _timestamp(event: Dict[str, Any]) -> datetime:
    return datetime.fromisoformat(event["ts"])


def _matches_filter(event: Dict[str, Any], spec: FeatureSpec) -> bool:
    if spec.filter_path is None:
        return True
    value = _value_at(event, spec.filter_path)
    if spec.filter_operator == "missing":
        return value is MISSING or value is None
    if value is MISSING or value is None:
        return False
    if spec.filter_operator == "eq":
        return _same_json_value(value, spec.filter_value)
    if spec.filter_operator == "lte":
        return type(value) is int and value <= spec.filter_value
    if spec.filter_operator == "gte":
        return type(value) is int and value >= spec.filter_value
    return False


def _matches_key(
    candidate: Dict[str, Any], current_key: Any, key_path: str
) -> bool:
    value = _value_at(candidate, key_path)
    return (
        value is not MISSING
        and value is not None
        and _same_json_value(value, current_key)
    )


def _feature_value(
    current: Dict[str, Any],
    history: Iterable[Dict[str, Any]],
    spec: FeatureSpec,
) -> Any:
    current_key = _value_at(current, spec.key_path)
    if current_key is MISSING or current_key is None:
        return None

    now = _timestamp(current)
    candidates: List[Dict[str, Any]] = []
    for prior in history:
        if prior.get("type") not in spec.event_types:
            continue
        if not _matches_key(prior, current_key, spec.key_path):
            continue
        if spec.window_minutes is not None:
            age = now - _timestamp(prior)
            if age < timedelta(0) or age > timedelta(minutes=spec.window_minutes):
                continue
        if _matches_filter(prior, spec):
            candidates.append(prior)

    if spec.include_current and current.get("type") in spec.event_types:
        if _matches_key(current, current_key, spec.key_path) and _matches_filter(
            current, spec
        ):
            candidates.append(current)

    if spec.operation == "count":
        return len(candidates)
    if spec.operation == "distinct":
        values = (
            _value_at(candidate, spec.value_path)
            for candidate in candidates
        )
        return len(
            {
                _typed_json_key(value)
                for value in values
                if value is not MISSING and value is not None
            }
        )
    if spec.operation in {"sum", "max"}:
        values = []
        for candidate in candidates:
            value = _value_at(candidate, spec.value_path)
            if type(value) is int:
                values.append(value)
        if spec.operation == "sum":
            return sum(values)
        return max(values) if values else None
    if spec.operation == "latest":
        if not candidates:
            return None
        value = _value_at(candidates[-1], spec.value_path)
        return None if value is MISSING else value
    if spec.operation.startswith("minutes_since"):
        for candidate in reversed(candidates):
            if spec.operation == "minutes_since_fail":
                if candidate.get("success") is not False:
                    continue
            elif spec.operation == "minutes_since_success":
                if candidate.get("success") is not True:
                    continue
            return int((now - _timestamp(candidate)).total_seconds() // 60)
        return None
    return None


def _beneficiary_minutes(
    event: Dict[str, Any], history: Iterable[Dict[str, Any]]
) -> Optional[int]:
    counterparty = event.get("counterparty")
    customer = event.get("customer")
    if not isinstance(counterparty, dict) or not isinstance(customer, dict):
        return None
    payee_id = counterparty.get("account_id")
    customer_id = customer.get("id")
    for prior in reversed(list(history)):
        beneficiary = prior.get("beneficiary")
        prior_customer = prior.get("customer")
        if (
            prior.get("type") == "BENEFICIARY_ADD"
            and isinstance(beneficiary, dict)
            and isinstance(prior_customer, dict)
            and _same_json_value(beneficiary.get("account_id"), payee_id)
            and _same_json_value(prior_customer.get("id"), customer_id)
        ):
            return int(
                (_timestamp(event) - _timestamp(prior)).total_seconds() // 60
            )
    return None


def _builtin_values(
    event: Dict[str, Any],
    balances: Dict[str, int],
    fraud_payees: Set[str],
    history: Iterable[Dict[str, Any]],
) -> Dict[str, Any]:
    values: Dict[str, Any] = {}
    event_type = event.get("type")
    customer = event.get("customer")
    customer = customer if isinstance(customer, dict) else {}
    if event_type in MONEY_OUT_TYPES:
        account_id = event.get("account_id")
        values["account.balance"] = balances.get(account_id)
        values["txn.hour"] = _timestamp(event).hour
        if "geo" in event and "home_geo" in customer:
            values["txn.geo_is_home"] = event["geo"] == customer["home_geo"]
        if "amount" in event and "avg_monthly_out" in customer:
            values["txn.amount_pct_of_monthly_avg"] = (
                event["amount"] * 100
            ) // max(1, customer["avg_monthly_out"])

    if event_type == "TRANSFER":
        counterparty = event.get("counterparty", {})
        first_seen = counterparty.get("first_seen")
        values["counterparty.is_new"] = first_seen is None
        if first_seen is not None:
            event_date = _timestamp(event).astimezone(DHAKA).date()
            first_seen_date = date.fromisoformat(first_seen)
            values["counterparty.first_seen_days"] = (
                event_date - first_seen_date
            ).days
        payee_id = counterparty.get("account_id")
        values["counterparty.confirmed_fraud"] = payee_id in fraud_payees
        values["counterparty.mins_since_beneficiary_add"] = (
            _beneficiary_minutes(event, history)
        )
    return values


def compute_facts(
    event: Dict[str, Any],
    history: Iterable[Dict[str, Any]],
    balances: Dict[str, int],
    fraud_payees: Set[str],
    requested: Iterable[str],
) -> Dict[str, Any]:
    requested_names = {
        name
        for name in requested
        if name in BUILTIN_FACTS or name in FEATURES
    }
    history_items = list(history)
    builtins = _builtin_values(event, balances, fraud_payees, history_items)
    facts: Dict[str, Any] = {}
    for name in sorted(requested_names):
        if name in BUILTIN_FACTS:
            facts[name] = builtins.get(name)
        else:
            facts[name] = _feature_value(
                event, history_items, FEATURES[name]
            )
    return facts
