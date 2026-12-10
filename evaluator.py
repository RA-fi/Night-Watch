import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from constants import (
    BUILTIN_FACTS,
    EVENT_KEYWORDS,
    FACT_KEYWORDS,
    FEATURES,
    RULE_OUTCOME_SEVERITY,
)
from features import MISSING


def _path_value(document: Dict[str, Any], path: str) -> Any:
    value: Any = document
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return MISSING
        value = value[part]
    return value


def _strict_equal(left: Any, right: Any) -> bool:
    return type(left) is type(right) and left == right


def _numeric(value: Any) -> bool:
    return type(value) is int


def _lookup_fact(
    keyword: str, event: Dict[str, Any], facts: Dict[str, Any]
) -> Any:
    if keyword.startswith("event."):
        if keyword not in EVENT_KEYWORDS:
            return MISSING
        value = _path_value(event, keyword[len("event."):])
        return MISSING if value is None else value
    if keyword not in FACT_KEYWORDS:
        return MISSING
    value = facts.get(keyword, MISSING)
    return MISSING if value is None else value


def evaluate_condition(
    condition: Dict[str, Any],
    event: Dict[str, Any],
    facts: Dict[str, Any],
) -> bool:
    if "all" in condition:
        return all(
            evaluate_condition(child, event, facts)
            for child in condition["all"]
        )
    if "any" in condition:
        return any(
            evaluate_condition(child, event, facts)
            for child in condition["any"]
        )
    if "not" in condition:
        return not evaluate_condition(condition["not"], event, facts)

    keyword = condition.get("fact")
    operator = condition.get("op")
    value = condition.get("value")
    actual = _lookup_fact(keyword, event, facts) if isinstance(
        keyword, str
    ) else MISSING
    if operator == "is_missing":
        return actual is MISSING
    if actual is MISSING or value is None and operator != "eq":
        return False

    if operator == "eq":
        return _strict_equal(actual, value)
    if operator == "neq":
        return _strict_equal(actual, value) is False and type(actual) is type(value)
    if operator in {"gt", "gte", "lt", "lte"}:
        if not _numeric(actual) or not _numeric(value):
            return False
        if operator == "gt":
            return actual > value
        if operator == "gte":
            return actual >= value
        if operator == "lt":
            return actual < value
        return actual <= value
    if operator in {"in", "not_in"}:
        if not isinstance(value, list):
            return False
        matched = any(_strict_equal(actual, item) for item in value)
        return matched if operator == "in" else not matched
    if operator == "contains_any":
        if not isinstance(actual, str) or not isinstance(value, list):
            return False
        normalized = unicodedata.normalize("NFC", actual).lower()
        return any(
            isinstance(item, str)
            and unicodedata.normalize("NFC", item).lower() in normalized
            for item in value
        )
    return False


def referenced_fact_names(condition: Any) -> Set[str]:
    names: Set[str] = set()
    if isinstance(condition, dict):
        if isinstance(condition.get("fact"), str):
            names.add(condition["fact"])
        for value in condition.values():
            names.update(referenced_fact_names(value))
    elif isinstance(condition, list):
        for child in condition:
            names.update(referenced_fact_names(child))
    return names


def enabled_rule_fact_names(rules: Iterable[Dict[str, Any]]) -> Set[str]:
    names: Set[str] = set()
    for rule in rules:
        if rule.get("enabled") is False:
            continue
        names.update(referenced_fact_names(rule.get("when")))
    return names & (set(BUILTIN_FACTS) | set(FEATURES))


def evaluate_ruleset(
    ruleset: Dict[str, Any],
    event: Dict[str, Any],
    facts: Dict[str, Any],
) -> Tuple[str, List[str], List[str], List[str]]:
    matched_rules: List[str] = []
    reasons: List[str] = []
    outcomes: List[str] = []
    freeze_rules: List[str] = []
    rules = sorted(
        (rule for rule in ruleset.get("rules", []) if rule.get("enabled")),
        key=lambda rule: (rule["priority"], rule["id"]),
    )
    for rule in rules:
        if not evaluate_condition(rule["when"], event, facts):
            continue
        matched_rules.append(rule["id"])
        then = rule["then"]
        outcomes.append(then["decision"])
        reason = then["reason"]
        if reason != "NONE" and reason not in reasons:
            reasons.append(reason)
        if then["decision"] == "DECLINE" and then.get("freeze") is True:
            freeze_rules.append(rule["id"])
        if rule["stop"]:
            break

    if outcomes:
        decision = max(outcomes, key=RULE_OUTCOME_SEVERITY.__getitem__)
        reason_codes = reasons or ["NONE"]
    else:
        default = ruleset["default"]
        decision = default["decision"]
        reason_codes = [default["reason"]]
    return decision, reason_codes, matched_rules, freeze_rules


def compute_used_facts(
    rules: Iterable[Dict[str, Any]], event: Dict[str, Any]
) -> Set[str]:
    return enabled_rule_fact_names(rules)
