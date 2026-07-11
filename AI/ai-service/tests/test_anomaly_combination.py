"""Tests for combine_anomalies — refined plan §4.7."""

from datetime import datetime, timedelta


from models.enums import (
    AnomalyTypeEnum,
    ProviderEnum,
)
from services import anomaly


def _a(
    typ, score=0.5, severity="MEDIUM", agent="AG-014", pid=ProviderEnum.BKASH, ts=None
):
    now_ts = ts or datetime(2026, 7, 11, 16, 0, 0)
    return {
        "type": typ,
        "score": score,
        "severity": severity,
        "agent_id": agent,
        "provider_id": pid,
        "detected_at": now_ts,
        "anomaly_id": f"ANM-{typ}",
        "evidence": {"transactions": []},
        "explanation_en": "t",
        "explanation_bn": "t",
        "recommendation": "verify",
        "threshold_used": 1.0,
    }


# All tests share a fixed "anchor" instant — combine_anomalies defaults
# now=datetime.utcnow() which is wall-clock and far from the test data.
NOW = datetime(2026, 7, 11, 16, 0, 0)


def test_no_combination_for_single_anomaly():
    out = anomaly.combine_anomalies(
        [_a(AnomalyTypeEnum.VELOCITY_SPIKE.value)],
        now=NOW,
    )
    assert len(out) == 1
    assert "composite_signal" not in out[0]


def test_no_combination_for_same_type():
    """Two VELOCITY_SPIKE anomalies on the same agent/provider — NOT a
    composite signal: same signal type, not independent."""
    out = anomaly.combine_anomalies(
        [
            _a(AnomalyTypeEnum.VELOCITY_SPIKE.value),
            _a(AnomalyTypeEnum.VELOCITY_SPIKE.value),
        ],
        now=NOW,
    )
    for a in out:
        assert "composite_signal" not in a


def test_composite_fires_on_two_distinct_types():
    out = anomaly.combine_anomalies(
        [
            _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, score=0.6),
            _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, score=0.7),
        ],
        now=NOW,
    )
    assert "composite_signal" in out[0]
    assert "composite_signal" in out[1]
    block = out[0]["composite_signal"]
    assert sorted(block["co_occurring_types"]) == sorted(
        ["VELOCITY_SPIKE", "REPEATED_AMOUNT"]
    )
    expected = 1.0 - (1 - 0.6) * (1 - 0.7)  # 0.88
    assert abs(block["composite_score"] - expected) < 0.01
    assert block["composite_severity"] == "HIGH"  # > 0.85


def test_composite_score_is_noisy_or():
    """Confirm the math: composite = 1 - prod(1 - p_i)."""
    a1 = _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, score=0.5)
    a2 = _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, score=0.5)
    a3 = _a(AnomalyTypeEnum.STRUCTURING_PATTERN.value, score=0.5)
    a1["provider_id"] = a2["provider_id"] = a3["provider_id"] = ProviderEnum.BKASH
    out = anomaly.combine_anomalies([a1, a2, a3], now=NOW)
    block = out[0]["composite_signal"]
    expected = 1 - (0.5**3)
    assert abs(block["composite_score"] - expected) < 0.01
    assert sorted(block["co_occurring_types"]) == sorted(
        [
            "VELOCITY_SPIKE",
            "REPEATED_AMOUNT",
            "STRUCTURING_PATTERN",
        ]
    )


def test_composite_severity_medium_below_threshold():
    out = anomaly.combine_anomalies(
        [
            _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, score=0.3),
            _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, score=0.3),
        ],
        now=NOW,
    )
    block = out[0]["composite_signal"]
    assert block["composite_severity"] == "MEDIUM"
    # 1 - (0.7 * 0.7) = 0.51, well below 0.85


def test_composite_only_on_same_agent_provider_pair():
    """Same type but different agents should NOT trigger composite."""
    out = anomaly.combine_anomalies(
        [
            _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, agent="AG-014"),
            _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, agent="AG-999"),
        ],
        now=NOW,
    )
    for a in out:
        assert "composite_signal" not in a


def test_composite_window_respects_time_gap():
    """Two distinct types but 60 minutes apart — out of 15-min window."""
    t0 = NOW
    a = _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, ts=t0)
    b = _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, ts=t0 + timedelta(minutes=60))
    out = anomaly.combine_anomalies([a, b], now=NOW)
    for x in out:
        assert "composite_signal" not in x


def test_ensemble_uses_provider_field_correctly_when_string():
    """The router will pass provider_id as a string (after Pydantic
    serialization). Ensemble must still group correctly."""
    out = anomaly.combine_anomalies(
        [
            _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, pid="bkash"),
            _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, pid="bkash"),
        ],
        now=NOW,
    )
    # Same logic as test_composite_fires_on_two_distinct_types — these
    # anomalies should group by the string "bkash" and stamp composite.
    assert "composite_signal" in out[0], (
        "String provider_id did not group — ensemble must accept either "
        "ProviderEnum or its string value to round-trip through FastAPI."
    )
    assert "composite_signal" in out[1]


def test_ensemble_separates_different_providers_in_string_form():
    """Two anomalies on different string provider_ids should NOT composite."""
    out = anomaly.combine_anomalies(
        [
            _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, pid="bkash"),
            _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, pid="nagad"),
        ],
        now=NOW,
    )
    for a in out:
        assert "composite_signal" not in a, (
            "Different string provider_ids wrongly grouped — bug in ensemble bucketing."
        )
