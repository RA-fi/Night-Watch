import asyncio
import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from constants import (
    BUILTIN_FACTS,
    DECISIONS,
    EVENT_FIELDS,
    EVENT_FIELD_DESCRIPTIONS,
    EVENT_KEYWORDS,
    EVENT_TYPE_MEANINGS,
    FACT_KEYWORDS,
    FEATURES,
    OPERATORS,
    REASONS,
)


class CompilationError(RuntimeError):
    pass


logger = logging.getLogger(__name__)


def _keyword_table() -> str:
    lines = ["Built-in facts:"]
    for name, description in sorted(BUILTIN_FACTS.items()):
        lines.append("- {}: {}".format(name, description))
    lines.append("Event fields:")
    for path in sorted(EVENT_FIELDS):
        lines.append(
            "- event.{}: {}".format(path, EVENT_FIELD_DESCRIPTIONS[path])
        )
    lines.append("Event types:")
    for event_type, meaning in sorted(EVENT_TYPE_MEANINGS.items()):
        lines.append("- {}: {}".format(event_type, meaning))
    lines.append("Historical features:")
    for name, spec in sorted(FEATURES.items()):
        detail = "{} over {} keyed by event.{}".format(
            spec.operation,
            ", ".join(sorted(spec.event_types)),
            spec.key_path,
        )
        if spec.window_minutes is not None:
            detail += " in the inclusive {} minute window".format(
                spec.window_minutes
            )
            detail += " [t - {}*60 seconds, t]".format(spec.window_minutes)
        else:
            detail += " over all earlier events"
        detail += "; current event counts: {}".format(
            "yes" if spec.include_current else "no"
        )
        if spec.value_path:
            detail += "; measured field: event.{}".format(spec.value_path)
        if spec.filter_path:
            detail += "; filter: event.{} {} {}".format(
                spec.filter_path, spec.filter_operator, spec.filter_value
            )
        if spec.operation == "minutes_since_fail":
            detail += "; only LOGIN events with success=false"
        elif spec.operation == "minutes_since_success":
            detail += "; only LOGIN events with success=true"
        if spec.operation == "distinct":
            detail += "; values of different JSON types are distinct"
        if spec.operation == "latest":
            detail += "; null if the latest matching event lacks the field"
        empty_value = (
            "null"
            if spec.operation in {"max", "latest"}
            or spec.operation.startswith("minutes_since")
            else "0"
        )
        detail += "; empty value: {}".format(empty_value)
        lines.append("- {}: {}".format(name, detail))
    return "\n".join(lines)


SYSTEM_PROMPT = """You compile one Night Watch spoken banking rule into a strict JSON AST.
Return a single JSON object with exactly these top-level keys: when, then, stop.
when is a condition using exactly one of:
  {{"fact":"keyword","op":"operator","value":JSON_VALUE}}
  {{"all":[condition,...]}}
  {{"any":[condition,...]}}
  {{"not":condition}}
then is {{"decision":"APPROVE|HOLD|DECLINE","reason":"ACCOUNT_TAKEOVER|MULE_ACTIVITY|SOCIAL_ENGINEERING_SCAM|CARD_TESTING|DORMANT_REACTIVATION|NONE","freeze":boolean}}.
stop is boolean.

Operators are eq, neq, gt, gte, lt, lte, in, not_in, contains_any, is_missing.
Use strict JSON types. gt/gte/lt/lte values are integers; in/not_in/contains_any values are arrays; contains_any contains strings. is_missing ignores value.
Conditions have at most 5 nested levels. A missing, null, wrong-type or undefined fact is false for every operator except is_missing; not turns false into true. Booleans are not integers.
Use only the exact meanings in the keyword table. Never invent fraud heuristics, fields, features, event types, thresholds, or nearby windows. If a concept/window is not defined, use "unknown.<short_slug>" so it is missing; never substitute a close window.

Spoken-rule conventions:
- Names are meanings, never code names or rule ids. Resolve each named concept to exactly one keyword.
- Numbers remain exact digits and values; open-text values in double quotes retain exact spelling, case, spacing, and Bangla.
- Map published enum words to their exact enum. Preserve JSON value types; booleans are not numbers.
- gte means "X or more" / "at least X"; lte means "X or less" / "no more than X"; gt means "more than X"; lt means "less than X". Do not infer vague boundaries.
- neq means "is not equal to" / "is something other than". `not` wraps exactly the negated group. is_missing means "is missing or null".
- in/not_in preserve every list element and its order. contains_any means substring matching after Unicode NFC normalization and lower-casing. Empty lists and groups retain their defined truth values.
- Preserve explicit all/any nesting; never flatten mixed grouping or infer an extra condition. Every spoken condition is represented, and purpose or context is not a condition.
- Translate the complete outcome: approve, hold, or decline; its stated reason; "and freeze the account" only when spoken; and the always-stated stop/continue instruction.

Decision enum: APPROVE, HOLD, DECLINE.
Reason enum: ACCOUNT_TAKEOVER, MULE_ACTIVITY, SOCIAL_ENGINEERING_SCAM, CARD_TESTING, DORMANT_REACTIVATION, NONE.
Event types: ANALYST_VERDICT, BENEFICIARY_ADD, BILL_PAY, CARD_TXN, DEVICE_CHANGE, LOGIN, MFS_CASHOUT, PASSWORD_RESET, REMITTANCE_IN, RULES_UPDATE, SALARY_CREDIT, SESSION_END, SESSION_START, SIM_SWAP, TRANSFER.
Customer segments: STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY, GENERAL.
Age bands: 18-25, 26-35, 36-45, 46-59, 60+.
Rails: NPSB, BEFTN, RTGS, INTERNAL. Entry modes: ONLINE, POS. Verdicts: FRAUD, LEGIT.

Complete keyword table:
{keyword_table}

Compile the supplied spoken rule. Output JSON only."""


def _strict_int(value: Any) -> bool:
    return type(value) is int


def _validate_condition(condition: Any, depth: int) -> None:
    if depth > 5:
        raise ValueError("condition nesting exceeds 5 levels")
    if not isinstance(condition, dict):
        raise ValueError("each condition must be an object")
    if "all" in condition or "any" in condition:
        if len(condition) != 1:
            raise ValueError("composite conditions contain one operator")
        key = "all" if "all" in condition else "any"
        children = condition[key]
        if not isinstance(children, list):
            raise ValueError("{} must be an array".format(key))
        for child in children:
            _validate_condition(child, depth + 1)
        return
    if "not" in condition:
        if len(condition) != 1:
            raise ValueError("not conditions contain one operator")
        _validate_condition(condition["not"], depth + 1)
        return
    if (
        not {"fact", "op"}.issubset(condition)
        or set(condition) - {"fact", "op", "value"}
    ):
        raise ValueError("leaf condition must contain fact and op only")
    leaf = condition["fact"]
    if not isinstance(leaf, str) or not leaf:
        raise ValueError("fact must be a non-empty string")
    if (
        leaf not in EVENT_KEYWORDS
        and leaf not in FACT_KEYWORDS
        and not (
            leaf.startswith("unknown.") and len(leaf) > len("unknown.")
        )
    ):
        raise ValueError("unsupported fact: {}".format(leaf))
    if "op" not in condition:
        raise ValueError("leaf condition must contain op")
    operator = condition["op"]
    if not isinstance(operator, str) or operator not in OPERATORS:
        raise ValueError("unsupported operator: {!r}".format(operator))
    if operator == "is_missing":
        return
    if "value" not in condition:
        raise ValueError("operator {} requires value".format(operator))
    value = condition["value"]
    if operator in {"gt", "gte", "lt", "lte"} and not _strict_int(value):
        raise ValueError("{} value must be an integer".format(operator))
    if operator in {"in", "not_in", "contains_any"} and not isinstance(
        value, list
    ):
        raise ValueError("{} value must be an array".format(operator))
    if operator == "contains_any" and any(
        not isinstance(item, str) for item in value
    ):
        raise ValueError("contains_any values must all be strings")


def validate_compiled_ast(value: Any) -> Dict[str, Any]:
    if not isinstance(value, dict) or set(value) != {"when", "then", "stop"}:
        raise ValueError("compiled rule must contain exactly when, then, stop")
    _validate_condition(value["when"], 1)
    if not isinstance(value["then"], dict):
        raise ValueError("then must be an object")
    then = value["then"]
    if set(then) - {"decision", "reason", "freeze"} or not {
        "decision", "reason"
    }.issubset(then):
        raise ValueError("then must contain decision and reason only")
    if (
        not isinstance(then["decision"], str)
        or then["decision"] not in DECISIONS
    ):
        raise ValueError("invalid decision")
    if not isinstance(then["reason"], str) or then["reason"] not in REASONS:
        raise ValueError("invalid reason")
    freeze = then.get("freeze", False)
    if type(freeze) is not bool:
        raise ValueError("freeze must be a boolean")
    if freeze and then["decision"] != "DECLINE":
        raise ValueError("freeze must be false unless decision is DECLINE")
    if type(value["stop"]) is not bool:
        raise ValueError("stop must be a boolean")
    normalized_then = dict(then)
    normalized_then["freeze"] = freeze
    return {
        "when": value["when"],
        "then": normalized_then,
        "stop": value["stop"],
    }


class RuleCompiler:
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout_seconds: float = 6.5,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv(
            "GEMINI_API_KEY"
        )
        self.model = model or os.getenv(
            "GEMINI_MODEL", "gemini-3.5-flash-lite"
        )
        self.timeout_seconds = timeout_seconds
        self.transport = transport
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._pending: Dict[str, asyncio.Task] = {}
        self._cache_lock = asyncio.Lock()
        self._prompt = SYSTEM_PROMPT.format(keyword_table=_keyword_table())

    async def compile_ruleset(self, ruleset: Dict[str, Any]) -> Dict[str, Any]:
        enabled_rules = [
            rule for rule in ruleset["rules"] if rule["enabled"]
        ]
        compiled = await asyncio.gather(
            *(
                self._compile_cached(rule["text"])
                for rule in enabled_rules
            )
        )
        rules = []
        for source, ast in zip(enabled_rules, compiled):
            rules.append(
                {
                    "id": source["id"],
                    "priority": source["priority"],
                    "enabled": True,
                    "when": ast["when"],
                    "then": ast["then"],
                    "stop": ast["stop"],
                }
            )
        return {
            "version": ruleset["version"],
            "default": dict(ruleset["default"]),
            "rules": rules,
        }

    async def _compile_cached(self, text: str) -> Dict[str, Any]:
        async with self._cache_lock:
            if text in self._cache:
                return self._cache[text]
            task = self._pending.get(text)
            if task is None:
                task = asyncio.create_task(self._compile_uncached(text))
                self._pending[text] = task
                task.add_done_callback(
                    lambda completed: self._compile_finished(text, completed)
                )
        return await asyncio.shield(task)

    def _compile_finished(self, text: str, task: asyncio.Task) -> None:
        if not task.cancelled():
            task.exception()
        asyncio.create_task(self._remove_pending(text, task))

    async def _remove_pending(self, text: str, task: asyncio.Task) -> None:
        async with self._cache_lock:
            if self._pending.get(text) is task:
                self._pending.pop(text, None)

    async def _compile_uncached(self, text: str) -> Dict[str, Any]:
        if not self.api_key:
            logger.error(
                "Rule compilation failed: GEMINI_API_KEY is not configured"
            )
            raise CompilationError("GEMINI_API_KEY is not configured")
        deadline = time.monotonic() + self.timeout_seconds
        feedback = None
        for attempt in range(2):
            try:
                response = await self._generate(text, feedback, deadline)
                compiled = validate_compiled_ast(response)
            except ValueError as exc:
                logger.exception(
                    "Compiled rule AST validation failed on attempt %s: %s",
                    attempt + 1,
                    exc,
                )
                feedback = str(exc)
                if attempt == 1:
                    raise CompilationError(
                        "Gemini returned an invalid rule AST: {}".format(exc)
                    ) from exc
                continue
            async with self._cache_lock:
                self._cache[text] = compiled
            return compiled
        raise CompilationError("rule compilation failed")

    async def _generate(
        self, text: str, feedback: Optional[str], deadline: float
    ) -> Any:
        contents = "Spoken rule:\n{}".format(text)
        if feedback is not None:
            contents += "\nValidation error to fix exactly: {}".format(feedback)
        body = {
            "systemInstruction": {"parts": [{"text": self._prompt}]},
            "contents": [{"role": "user", "parts": [{"text": contents}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
            },
        }
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "{}:generateContent".format(self.model)
        )
        retry_delays = (0.4, 1.0)
        retryable_statuses = {429, 500, 503}
        for attempt in range(len(retry_delays) + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.error("Gemini request failed: compilation deadline expired")
                raise CompilationError("rule compilation timed out")
            try:
                timeout = httpx.Timeout(remaining)
                async with httpx.AsyncClient(
                    timeout=timeout, transport=self.transport
                ) as client:
                    response = await asyncio.wait_for(
                        client.post(
                            url,
                            headers={"x-goog-api-key": self.api_key},
                            json=body,
                        ),
                        timeout=remaining,
                    )
                    response.raise_for_status()
                    result = response.json()
                break
            except httpx.HTTPStatusError as exc:
                error_message = _gemini_error_message(exc.response)
                delay = (
                    retry_delays[attempt]
                    if attempt < len(retry_delays)
                    else None
                )
                remaining = deadline - time.monotonic()
                if (
                    exc.response.status_code in retryable_statuses
                    and delay is not None
                    and remaining > delay
                ):
                    logger.exception(
                        "Gemini request failed: HTTP %s: %s; retrying in %.1fs",
                        exc.response.status_code,
                        error_message,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                logger.exception(
                    "Gemini request failed: HTTP %s: %s",
                    exc.response.status_code,
                    error_message,
                )
                raise CompilationError(
                    "Gemini request failed: HTTP {}: {}".format(
                        exc.response.status_code, error_message
                    )
                ) from exc
            except asyncio.TimeoutError as exc:
                logger.exception("Gemini request exceeded compilation deadline")
                raise CompilationError("rule compilation timed out") from exc
            except httpx.HTTPError as exc:
                logger.exception("Gemini request failed: %s", exc)
                raise CompilationError("Gemini request failed") from exc
            except json.JSONDecodeError as exc:
                logger.exception("Gemini returned invalid JSON: %s", exc)
                raise CompilationError("Gemini returned invalid JSON") from exc

        try:
            text_result = result["candidates"][0]["content"]["parts"][0]["text"]
            fenced = re.fullmatch(
                r"```(?:json)?[ \t]*\r?\n?(.*?)\r?\n?```",
                text_result.strip(),
                flags=re.IGNORECASE | re.DOTALL,
            )
            if fenced is not None:
                text_result = fenced.group(1)
            parsed = json.loads(text_result)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            logger.exception("Gemini response did not contain a valid rule AST")
            raise CompilationError("Gemini response has no valid rule AST") from exc
        return parsed


def _gemini_error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except json.JSONDecodeError:
        return response.text
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
    return response.text
