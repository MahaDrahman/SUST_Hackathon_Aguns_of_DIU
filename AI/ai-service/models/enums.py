"""All Enums used across the AI service.

Why a dedicated file: keeping Enum definitions in one place makes the
forbidden-word pre-commit hook easier to audit and lets the Node.js team
generate a single TS enum definition from OpenAPI.
"""

from enum import Enum


class ProviderEnum(str, Enum):
    BKASH = "bkash"
    NAGAD = "nagad"
    ROCKET = "rocket"
    CASH = "cash"  # shared physical drawer


class ConfidenceEnum(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class SeverityEnum(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class ScopeEnum(str, Enum):
    PROVIDER = "provider"
    CASH = "cash"
    AGGREGATE = "aggregate"


class RegimeEnum(str, Enum):
    NORMAL = "NORMAL"
    VOLATILE = "VOLATILE"


class FeedStatusEnum(str, Enum):
    FRESH = "FRESH"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class AnomalyTypeEnum(str, Enum):
    VELOCITY_SPIKE = "VELOCITY_SPIKE"  # Pattern 1
    REPEATED_AMOUNT = "REPEATED_AMOUNT"  # Pattern 2
    STRUCTURING_PATTERN = "STRUCTURING_PATTERN"  # Pattern 3
    CIRCULAR_ACTIVITY = "CIRCULAR_ACTIVITY"  # Pattern 4
    BALANCE_CONFLICT = "BALANCE_CONFLICT"  # Pattern 5
    ODD_HOUR_ACTIVITY = "ODD_HOUR_ACTIVITY"  # Pattern 6a
    IMPLAUSIBLE_TRAVEL = "IMPLAUSIBLE_TRAVEL"  # Pattern 6b
    ABNORMAL_FAILURE_RATE = "ABNORMAL_FAILURE_RATE"  # Pattern 7
    FAN_IN_PATTERN = "FAN_IN_PATTERN"  # Pattern 8
    RATIO_DRIFT = "RATIO_DRIFT"  # Pattern 9
    CROSS_PROVIDER_TIMING = "CROSS_PROVIDER_TIMING"  # Pattern 10


# The five allowed recommendation values. Each is a soft advisory — no
# hard action verbs are valid values. The strings are checked at
# template-substitute time as well, but the Enum is the schema-level
# guarantee.
class RecommendationEnum(str, Enum):
    UNUSUAL = "unusual"
    REQUIRES_REVIEW = "requires_review"
    VERIFY = "verify"
    MONITOR = "monitor"
    INVESTIGATE = "investigate"


# Follow-up workflow verbs. These describe the *next action* to take
# after reviewing an anomaly — distinct from `RecommendationEnum` which
# is the soft advisory tone (e.g., "requires_review"). A high-severity
# velocity spike may have recommendation=requires_review but the followup
# action escalates to an area manager. The mapping is in
# templates/response_map.json.
class FollowupActionEnum(str, Enum):
    NO_ACTION = "no_action"  # log only
    MONITOR_ONLY = "monitor_only"  # passive watching
    VERIFY_WITH_AGENT = "verify_with_agent"  # phone/IM the agent
    REQUEST_FIELD_OFFICER = "request_field_officer"  # field officer visit
    REQUEST_TOPUP = "request_topup"  # cash-flow action
    HOLD_FOR_AUDIT = "hold_for_audit"  # flag for daily audit
    ESCALATE_PROVIDER_OPS = "escalate_provider_ops"  # provider outage etc
    ESCALATE_AREA_MANAGER = "escalate_area_manager"  # area manager review
    ESCALATE_FRAUD_TEAM = "escalate_fraud_team"  # fraud-team triage
