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
    VELOCITY_SPIKE = "VELOCITY_SPIKE"
    REPEATED_AMOUNT = "REPEATED_AMOUNT"
    BALANCE_CONFLICT = "BALANCE_CONFLICT"
    STRUCTURING_PATTERN = "STRUCTURING_PATTERN"        # NEW in refined plan
    ABNORMAL_FAILURE_RATE = "ABNORMAL_FAILURE_RATE"  # NEW in refined plan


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
