from dataclasses import dataclass
from typing import Dict, FrozenSet, Optional, Tuple


EVENT_TYPES = frozenset(
    {
        "ANALYST_VERDICT",
        "BENEFICIARY_ADD",
        "BILL_PAY",
        "CARD_TXN",
        "DEVICE_CHANGE",
        "LOGIN",
        "MFS_CASHOUT",
        "PASSWORD_RESET",
        "REMITTANCE_IN",
        "RULES_UPDATE",
        "SALARY_CREDIT",
        "SESSION_END",
        "SESSION_START",
        "SIM_SWAP",
        "TRANSFER",
    }
)

MONEY_IN_TYPES = frozenset({"SALARY_CREDIT", "REMITTANCE_IN"})
MONEY_OUT_TYPES = frozenset(
    {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
)
MONEY_TYPES = MONEY_IN_TYPES | MONEY_OUT_TYPES
OUTGOING_TYPES = MONEY_OUT_TYPES

DECISIONS = frozenset({"APPROVE", "HOLD", "DECLINE"})
REASONS = frozenset(
    {
        "ACCOUNT_TAKEOVER",
        "MULE_ACTIVITY",
        "SOCIAL_ENGINEERING_SCAM",
        "CARD_TESTING",
        "DORMANT_REACTIVATION",
        "NONE",
    }
)
OPERATORS = frozenset(
    {
        "eq",
        "neq",
        "gt",
        "gte",
        "lt",
        "lte",
        "in",
        "not_in",
        "contains_any",
        "is_missing",
    }
)

CUSTOMER_FIELDS = frozenset(
    {
        "customer.id",
        "customer.segment",
        "customer.age_band",
        "customer.account_age_days",
        "customer.last_active_days",
        "customer.avg_monthly_out",
        "customer.home_geo",
    }
)

EVENT_FIELDS = frozenset(
    {
        "type",
        "amount",
        "account_id",
        "customer.id",
        "customer.segment",
        "customer.age_band",
        "customer.account_age_days",
        "customer.last_active_days",
        "customer.avg_monthly_out",
        "customer.home_geo",
        "geo",
        "device_id",
        "rail",
        "memo",
        "counterparty.account_id",
        "counterparty.bank",
        "counterparty.name",
        "counterparty.first_seen",
        "agent_id",
        "card_id",
        "merchant.id",
        "merchant.category",
        "merchant.country",
        "entry_mode",
        "biller_category",
        "source",
        "source_country",
        "success",
        "old_device_id",
        "new_device_id",
        "method",
        "beneficiary.account_id",
        "beneficiary.bank",
        "beneficiary.name",
        "ref_seq",
        "verdict",
    }
)

EVENT_KEYWORDS = frozenset("event." + path for path in EVENT_FIELDS)

EVENT_FIELD_DESCRIPTIONS = {
    "type": "event type enum",
    "amount": "positive integer amount in whole Taka, on money events",
    "account_id": "customer's Byte City Bank account, on money events",
    "customer.id": "customer identifier",
    "customer.segment": "STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY, GENERAL",
    "customer.age_band": "18-25, 26-35, 36-45, 46-59, 60+",
    "customer.account_age_days": "non-negative integer age of the account in days",
    "customer.last_active_days": "non-negative integer days since prior activity",
    "customer.avg_monthly_out": "non-negative integer monthly outgoing average in Taka",
    "customer.home_geo": "customer's usual city or district",
    "geo": "city or district of a transfer, cash-out or login",
    "device_id": "device used for a transfer, login or password reset",
    "rail": "NPSB, BEFTN, RTGS or INTERNAL",
    "memo": "optional free-text transfer or cash-out memo",
    "counterparty.account_id": "transfer payee account",
    "counterparty.bank": "transfer payee bank",
    "counterparty.name": "transfer payee name",
    "counterparty.first_seen": "transfer payee first-paid date (YYYY-MM-DD) or null",
    "agent_id": "MFS cash-out agent",
    "card_id": "card used for a card payment",
    "merchant.id": "card-payment merchant identifier",
    "merchant.category": "card-payment merchant category",
    "merchant.country": "card-payment merchant country",
    "entry_mode": "ONLINE or POS",
    "biller_category": "bill-payment category",
    "source": "salary-credit source",
    "source_country": "remittance source country",
    "success": "boolean login result",
    "old_device_id": "device before a device change",
    "new_device_id": "device after a device change",
    "method": "password-reset method",
    "beneficiary.account_id": "newly saved beneficiary account",
    "beneficiary.bank": "newly saved beneficiary bank",
    "beneficiary.name": "newly saved beneficiary name",
    "ref_seq": "earlier event sequence referenced by an analyst verdict",
    "verdict": "FRAUD or LEGIT analyst verdict",
}

EVENT_TYPE_MEANINGS = {
    "ANALYST_VERDICT": "analyst's FRAUD or LEGIT verdict on an earlier event",
    "BENEFICIARY_ADD": "customer saves a new payee",
    "BILL_PAY": "bill payment from the customer's account",
    "CARD_TXN": "card payment at a merchant",
    "DEVICE_CHANGE": "customer changes the account's device",
    "LOGIN": "customer login attempt",
    "MFS_CASHOUT": "cash withdrawn through a mobile financial services agent",
    "PASSWORD_RESET": "customer password reset",
    "REMITTANCE_IN": "incoming international remittance",
    "RULES_UPDATE": "complete replacement ruleset for subsequent events",
    "SALARY_CREDIT": "salary credited to the customer's account",
    "SESSION_END": "end of the micro-night",
    "SESSION_START": "start of the micro-night and its configuration",
    "SIM_SWAP": "customer's SIM card is replaced",
    "TRANSFER": "money sent to a payee over a transfer rail",
}

BUILTIN_FACTS = {
    "account.balance": "integer: available balance before the money-out event",
    "txn.hour": "integer: Dhaka clock hour of the money-out event, 0 through 23",
    "txn.geo_is_home": "boolean: event.geo exactly equals event.customer.home_geo",
    "txn.amount_pct_of_monthly_avg": (
        "integer: floor(amount * 100 / max(1, customer.avg_monthly_out))"
    ),
    "counterparty.is_new": (
        "boolean: counterparty.first_seen is null, TRANSFER only"
    ),
    "counterparty.first_seen_days": (
        "integer: Dhaka calendar days since first_seen; missing when null, TRANSFER only"
    ),
    "counterparty.confirmed_fraud": (
        "boolean: payee has an earlier FRAUD analyst verdict, TRANSFER only"
    ),
    "counterparty.mins_since_beneficiary_add": (
        "integer: floor minutes since this customer added this payee; TRANSFER only"
    ),
}

BUILTIN_TYPES = {
    "account.balance": int,
    "txn.hour": int,
    "txn.geo_is_home": bool,
    "txn.amount_pct_of_monthly_avg": int,
    "counterparty.is_new": bool,
    "counterparty.first_seen_days": int,
    "counterparty.confirmed_fraud": bool,
    "counterparty.mins_since_beneficiary_add": int,
}


@dataclass(frozen=True)
class FeatureSpec:
    event_types: FrozenSet[str]
    key_path: str
    operation: str
    value_path: Optional[str] = None
    window_minutes: Optional[int] = None
    include_current: bool = False
    filter_path: Optional[str] = None
    filter_operator: Optional[str] = None
    filter_value: object = None


def _add_features(
    result: Dict[str, FeatureSpec],
    names: Tuple[str, ...],
    event_types: Tuple[str, ...],
    key_path: str,
    operation: str,
    value_path: Optional[str] = None,
    window_minutes: Optional[int] = None,
    include_current: bool = False,
    filter_path: Optional[str] = None,
    filter_operator: Optional[str] = None,
    filter_value: object = None,
) -> None:
    spec = FeatureSpec(
        event_types=frozenset(event_types),
        key_path=key_path,
        operation=operation,
        value_path=value_path,
        window_minutes=window_minutes,
        include_current=include_current,
        filter_path=filter_path,
        filter_operator=filter_operator,
        filter_value=filter_value,
    )
    for name in names:
        result["f." + name] = spec


def _build_features() -> Dict[str, FeatureSpec]:
    features: Dict[str, FeatureSpec] = {}
    _add_features(
        features, ("agents_90m",), ("MFS_CASHOUT",), "account_id",
        "distinct", "agent_id", 90, True
    )
    _add_features(
        features, ("bills_20m",), ("BILL_PAY",), "account_id",
        "count", window_minutes=20
    )
    for name, window in (("card_cnt_5m", 5), ("card_count_10m", 10),
                         ("card_txn_15m", 15), ("card_30m", 30)):
        features["f." + name] = FeatureSpec(
            frozenset({"CARD_TXN"}), "card_id", "count",
            window_minutes=window
        )
    _add_features(
        features, ("card_max_120m",), ("CARD_TXN",), "card_id",
        "max", "amount", 120, True
    )
    _add_features(
        features, ("card_max_30m",), ("CARD_TXN",), "card_id",
        "max", "amount", 30
    )
    _add_features(
        features, ("small_card_10m",), ("CARD_TXN",), "card_id",
        "count", window_minutes=10, filter_path="amount",
        filter_operator="lte", filter_value=100
    )
    _add_features(
        features, ("cash_count_60m",), ("MFS_CASHOUT",), "customer.id",
        "count", window_minutes=60
    )
    _add_features(
        features, ("cash_max_45m",), ("MFS_CASHOUT",), "account_id",
        "max", "amount", 45
    )
    _add_features(
        features, ("cashouts_10m",), ("MFS_CASHOUT",), "account_id",
        "count", window_minutes=10
    )
    for name, window, include_current in (
        ("cp_senders_30m", 30, True),
        ("payers_60m", 60, False),
        ("senders_15m", 15, True),
        ("senders_to_cp_60m", 60, True),
    ):
        _add_features(
            features, (name,), ("TRANSFER",), "counterparty.account_id",
            "distinct", "account_id", window, include_current
        )
    _add_features(
        features, ("cust_amt_60m",), ("TRANSFER", "LOGIN"),
        "customer.id", "sum", "amount", 60
    )
    _add_features(
        features, ("dev_big_60m",), ("TRANSFER", "MFS_CASHOUT"),
        "device_id", "count", window_minutes=60,
        filter_path="amount", filter_operator="gte", filter_value=10000
    )
    _add_features(
        features, ("dev_fail_30m",), ("LOGIN",), "device_id", "count",
        window_minutes=30, filter_path="success",
        filter_operator="eq", filter_value=False
    )
    _add_features(
        features, ("dev_people_60m",), ("LOGIN", "TRANSFER"),
        "device_id", "distinct", "customer.id", 60
    )
    _add_features(
        features, ("devices_60m",), ("LOGIN",), "customer.id",
        "distinct", "device_id", 60
    )
    _add_features(
        features, ("failed_25m",), ("LOGIN",), "customer.id", "count",
        window_minutes=25, filter_path="success",
        filter_operator="eq", filter_value=False
    )
    for window in (20, 30, 45, 60):
        _add_features(
            features, ("failed_logins_{}m".format(window),), ("LOGIN",),
            "customer.id", "count", window_minutes=window,
            filter_path="success", filter_operator="eq", filter_value=False
        )
    for name, event_types, value_path, operation in (
        ("last_memo", ("TRANSFER",), "memo", "latest"),
        ("last_out_memo", ("TRANSFER", "MFS_CASHOUT"), "memo", "latest"),
        ("last_reset_method", ("PASSWORD_RESET",), "method", "latest"),
        ("new_device", ("DEVICE_CHANGE",), "new_device_id", "latest"),
        ("mins_since_device_change", ("DEVICE_CHANGE",), None, "minutes_since"),
        ("mins_since_fail", ("LOGIN",), None, "minutes_since_fail"),
        ("mins_since_login", ("LOGIN",), None, "minutes_since_success"),
        ("mins_since_out", tuple(OUTGOING_TYPES), None, "minutes_since"),
        ("mins_since_reset", ("PASSWORD_RESET",), None, "minutes_since"),
        ("mins_since_sim_swap", ("SIM_SWAP",), None, "minutes_since"),
    ):
        key_path = "account_id" if name in {
            "last_memo", "last_out_memo", "mins_since_out"
        } else "customer.id"
        _add_features(
            features, (name,), event_types, key_path, operation, value_path
        )
    _add_features(
        features, ("out_cnt_60m",), tuple(OUTGOING_TYPES),
        "account_id", "count", window_minutes=60
    )
    for window in (10, 15, 20, 25, 30):
        _add_features(
            features, ("out_count_{}m".format(window),),
            tuple(OUTGOING_TYPES), "account_id", "count",
            window_minutes=window
        )
    _add_features(
        features, ("out_new_sum_90m",), ("TRANSFER",), "account_id",
        "sum", "amount", 90, filter_path="counterparty.first_seen",
        filter_operator="missing"
    )
    for window in (15, 30, 60, 90):
        _add_features(
            features, ("out_sum_{}m".format(window),),
            tuple(OUTGOING_TYPES), "account_id", "sum", "amount", window
        )
    _add_features(
        features, ("out_sum_30m_inc",), tuple(OUTGOING_TYPES),
        "account_id", "sum", "amount", 30, True
    )
    _add_features(
        features, ("tr_max_60m",), ("TRANSFER",), "account_id",
        "max", "amount", 60
    )
    return features


FEATURES = _build_features()
FACT_KEYWORDS = frozenset(BUILTIN_FACTS) | frozenset(FEATURES)


EVENT_REQUIRED_FIELDS = {
    "ANALYST_VERDICT": ("ref_seq", "verdict"),
    "BENEFICIARY_ADD": ("customer", "beneficiary"),
    "BILL_PAY": ("customer", "account_id", "amount", "biller_category"),
    "CARD_TXN": (
        "customer", "account_id", "amount", "card_id", "merchant",
        "entry_mode",
    ),
    "DEVICE_CHANGE": ("customer", "old_device_id", "new_device_id"),
    "LOGIN": ("customer", "device_id", "geo", "success"),
    "MFS_CASHOUT": ("customer", "account_id", "amount", "agent_id", "geo"),
    "PASSWORD_RESET": ("customer", "device_id", "method"),
    "REMITTANCE_IN": ("customer", "account_id", "amount", "source_country"),
    "RULES_UPDATE": ("rules",),
    "SALARY_CREDIT": ("customer", "account_id", "amount", "source"),
    "SESSION_END": (),
    "SESSION_START": ("config",),
    "SIM_SWAP": ("customer",),
    "TRANSFER": (
        "customer", "account_id", "amount", "rail", "device_id",
        "geo", "counterparty",
    ),
}

CUSTOMER_EVENT_TYPES = frozenset(
    event_type
    for event_type, fields in EVENT_REQUIRED_FIELDS.items()
    if "customer" in fields
)

EVENT_FIELD_TYPES = {
    "account_id": str,
    "amount": int,
    "rail": str,
    "device_id": str,
    "geo": str,
    "memo": str,
    "agent_id": str,
    "card_id": str,
    "entry_mode": str,
    "biller_category": str,
    "source": str,
    "source_country": str,
    "success": bool,
    "old_device_id": str,
    "new_device_id": str,
    "method": str,
    "ref_seq": int,
    "verdict": str,
}

CUSTOMER_FIELD_TYPES = {
    "id": str,
    "segment": str,
    "age_band": str,
    "account_age_days": int,
    "last_active_days": int,
    "avg_monthly_out": int,
    "home_geo": str,
}

CUSTOMER_SEGMENTS = frozenset(
    {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
)
AGE_BANDS = frozenset({"18-25", "26-35", "36-45", "46-59", "60+"})
RAILS = frozenset({"NPSB", "BEFTN", "RTGS", "INTERNAL"})
ENTRY_MODES = frozenset({"ONLINE", "POS"})
VERDICTS = frozenset({"FRAUD", "LEGIT"})

RULE_OUTCOME_SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}
