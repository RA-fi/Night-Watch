import re
from datetime import datetime
from typing import Annotated, Dict, List, Literal, Optional, Type

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    ValidationError as PydanticValidationError,
    model_validator,
)

from constants import EVENT_TYPES


TIMESTAMP_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$"
)
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ENVELOPE_FIELDS = ("session_id", "seq", "type", "ts", "received_at")


def _validate_timestamp(value: str) -> str:
    if not TIMESTAMP_PATTERN.fullmatch(value):
        raise ValueError("timestamp must use YYYY-MM-DDTHH:MM:SS+06:00")
    try:
        datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("timestamp is not a valid date and time") from exc
    return value


def _validate_date(value: str) -> str:
    if not DATE_PATTERN.fullmatch(value):
        raise ValueError("date must use YYYY-MM-DD")
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("date is not valid") from exc
    return value


NonEmptyString = Annotated[StrictStr, Field(min_length=1)]
Timestamp = Annotated[StrictStr, AfterValidator(_validate_timestamp)]
Date = Annotated[StrictStr, AfterValidator(_validate_date)]
PositiveInteger = Annotated[StrictInt, Field(gt=0)]
SequenceNumber = Annotated[StrictInt, Field(ge=1)]
NonNegativeInteger = Annotated[StrictInt, Field(ge=0)]


class SchemaModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Customer(SchemaModel):
    id: NonEmptyString
    segment: Literal[
        "STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"
    ]
    age_band: Literal["18-25", "26-35", "36-45", "46-59", "60+"]
    account_age_days: NonNegativeInteger
    last_active_days: NonNegativeInteger
    avg_monthly_out: NonNegativeInteger
    home_geo: NonEmptyString


class SessionAccount(SchemaModel):
    account_id: NonEmptyString
    customer_id: NonEmptyString
    balance: NonNegativeInteger


class RuleDefault(SchemaModel):
    decision: Literal["APPROVE", "HOLD", "DECLINE"]
    reason: Literal[
        "ACCOUNT_TAKEOVER",
        "MULE_ACTIVITY",
        "SOCIAL_ENGINEERING_SCAM",
        "CARD_TESTING",
        "DORMANT_REACTIVATION",
        "NONE",
    ]


class Rule(SchemaModel):
    id: NonEmptyString
    priority: StrictInt
    enabled: StrictBool
    text: NonEmptyString


class Ruleset(SchemaModel):
    version: NonEmptyString
    default: RuleDefault
    rules: List[Rule]


class SessionConfig(SchemaModel):
    night_start: Timestamp
    night_end: Timestamp
    hold_capacity_per_hour: NonNegativeInteger
    gap_timeout_ms: NonNegativeInteger
    accounts: List[SessionAccount] = Field(min_length=1)
    rules: Ruleset

    @model_validator(mode="after")
    def validate_session_config(self) -> "SessionConfig":
        if datetime.fromisoformat(self.night_end) <= datetime.fromisoformat(
            self.night_start
        ):
            raise ValueError("night_end must be after night_start")
        account_ids = [account.account_id for account in self.accounts]
        customer_ids = [account.customer_id for account in self.accounts]
        if len(set(account_ids)) != len(account_ids):
            raise ValueError("account ids must be unique")
        if len(set(customer_ids)) != len(customer_ids):
            raise ValueError("each customer must own exactly one account")
        return self


class Counterparty(SchemaModel):
    account_id: NonEmptyString
    bank: NonEmptyString
    name: NonEmptyString
    first_seen: Optional[Date] = Field(...)


class Beneficiary(SchemaModel):
    account_id: NonEmptyString
    bank: NonEmptyString
    name: NonEmptyString


class Merchant(SchemaModel):
    id: NonEmptyString
    category: NonEmptyString
    country: NonEmptyString


class EventEnvelope(SchemaModel):
    session_id: NonEmptyString
    seq: SequenceNumber
    type: StrictStr
    ts: Timestamp
    received_at: Timestamp

    @model_validator(mode="after")
    def validate_received_at(self) -> "EventEnvelope":
        if datetime.fromisoformat(self.received_at) < datetime.fromisoformat(
            self.ts
        ):
            raise ValueError("received_at must not be earlier than ts")
        return self


class AnalystVerdictEvent(EventEnvelope):
    type: Literal["ANALYST_VERDICT"]
    ref_seq: SequenceNumber
    verdict: Literal["FRAUD", "LEGIT"]

    @model_validator(mode="after")
    def validate_reference(self) -> "AnalystVerdictEvent":
        if self.ref_seq >= self.seq:
            raise ValueError("ref_seq must refer to an earlier event")
        return self


class BeneficiaryAddEvent(EventEnvelope):
    type: Literal["BENEFICIARY_ADD"]
    customer: Customer
    beneficiary: Beneficiary


class BillPayEvent(EventEnvelope):
    type: Literal["BILL_PAY"]
    customer: Customer
    account_id: NonEmptyString
    amount: PositiveInteger
    biller_category: NonEmptyString


class CardTransactionEvent(EventEnvelope):
    type: Literal["CARD_TXN"]
    customer: Customer
    account_id: NonEmptyString
    amount: PositiveInteger
    card_id: NonEmptyString
    merchant: Merchant
    entry_mode: Literal["ONLINE", "POS"]


class DeviceChangeEvent(EventEnvelope):
    type: Literal["DEVICE_CHANGE"]
    customer: Customer
    old_device_id: NonEmptyString
    new_device_id: NonEmptyString


class LoginEvent(EventEnvelope):
    type: Literal["LOGIN"]
    customer: Customer
    device_id: NonEmptyString
    geo: NonEmptyString
    success: StrictBool


class MfsCashoutEvent(EventEnvelope):
    type: Literal["MFS_CASHOUT"]
    customer: Customer
    account_id: NonEmptyString
    amount: PositiveInteger
    agent_id: NonEmptyString
    geo: NonEmptyString
    memo: Optional[StrictStr] = None


class PasswordResetEvent(EventEnvelope):
    type: Literal["PASSWORD_RESET"]
    customer: Customer
    device_id: NonEmptyString
    method: NonEmptyString


class RemittanceInEvent(EventEnvelope):
    type: Literal["REMITTANCE_IN"]
    customer: Customer
    account_id: NonEmptyString
    amount: PositiveInteger
    source_country: NonEmptyString


class RulesUpdateEvent(EventEnvelope):
    type: Literal["RULES_UPDATE"]
    rules: Ruleset


class SalaryCreditEvent(EventEnvelope):
    type: Literal["SALARY_CREDIT"]
    customer: Customer
    account_id: NonEmptyString
    amount: PositiveInteger
    source: NonEmptyString


class SessionEndEvent(EventEnvelope):
    type: Literal["SESSION_END"]


class SessionStartEvent(EventEnvelope):
    type: Literal["SESSION_START"]
    config: SessionConfig


class SimSwapEvent(EventEnvelope):
    type: Literal["SIM_SWAP"]
    customer: Customer


class TransferEvent(EventEnvelope):
    type: Literal["TRANSFER"]
    customer: Customer
    account_id: NonEmptyString
    amount: PositiveInteger
    rail: Literal["NPSB", "BEFTN", "RTGS", "INTERNAL"]
    device_id: NonEmptyString
    geo: NonEmptyString
    counterparty: Counterparty
    memo: Optional[StrictStr] = None


EVENT_MODELS: Dict[str, Type[EventEnvelope]] = {
    "ANALYST_VERDICT": AnalystVerdictEvent,
    "BENEFICIARY_ADD": BeneficiaryAddEvent,
    "BILL_PAY": BillPayEvent,
    "CARD_TXN": CardTransactionEvent,
    "DEVICE_CHANGE": DeviceChangeEvent,
    "LOGIN": LoginEvent,
    "MFS_CASHOUT": MfsCashoutEvent,
    "PASSWORD_RESET": PasswordResetEvent,
    "REMITTANCE_IN": RemittanceInEvent,
    "RULES_UPDATE": RulesUpdateEvent,
    "SALARY_CREDIT": SalaryCreditEvent,
    "SESSION_END": SessionEndEvent,
    "SESSION_START": SessionStartEvent,
    "SIM_SWAP": SimSwapEvent,
    "TRANSFER": TransferEvent,
}


class ValidationError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _error_code(error: PydanticValidationError) -> str:
    issue = error.errors()[0]
    if issue["type"] == "missing":
        return "MISSING_FIELD"
    if issue.get("input") is None and not (
        issue["type"] == "model_type"
        and issue["loc"]
        and isinstance(issue["loc"][-1], int)
    ):
        return "MISSING_FIELD"
    return "INVALID_FIELD"


def validate_event(event: object) -> Dict[str, object]:
    if not isinstance(event, dict):
        raise ValidationError("MALFORMED_JSON")
    for field in ENVELOPE_FIELDS:
        if field not in event or event[field] is None:
            raise ValidationError("MISSING_FIELD:{}".format(field))

    event_type = event["type"]
    if not isinstance(event_type, str) or not event_type:
        raise ValidationError("INVALID_FIELD:type")
    if event_type not in EVENT_TYPES:
        raise ValidationError("UNKNOWN_TYPE")

    model = EVENT_MODELS[event_type]
    try:
        parsed = model.model_validate(event)
    except PydanticValidationError as exc:
        code = _error_code(exc)
        location = ".".join(str(part) for part in exc.errors()[0]["loc"])
        raise ValidationError("{}:{}".format(code, location)) from exc

    return parsed.model_dump(exclude_unset=True)
