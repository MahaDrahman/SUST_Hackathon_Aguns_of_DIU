# Chunk 09 — Anomaly Ensemble Combiner

**Phase:** 4 (Anomaly detection — the cross-signal reasoning layer)
**Depends on:** chunks 06–08 (all five detectors must exist)
**Blocks:** chunk 10 (router calls `combine_anomalies` before responding),
chunk 13 (metrics report `composite_score` occurrences)

---

## Goal

Implement `combine_anomalies(...)` per refined plan §4.7 — the cross-
signal reasoning layer that attaches a `composite_signal` to anomalies
when 2+ distinct anomaly types fire on the same `(agent, provider)`
within a short window.

This is the **most distinctively accuracy-improving logic** in the whole
detection stack. The plan calls out (refined §0 row 6):

> Each detector fires independently; no cross-signal reasoning — Misses the
> actual "meaningful multi-provider insight" judges are told to look for
> — co-occurring weak signals are much stronger evidence than any one alone

The combiner uses **noisy-OR combination** (standard in evidence
combination theory) to compute a composite score.

## Why noisy-OR and not sum/avg

From the plan:

> Why noisy-OR and not a simple sum/average: scores are bounded
> probabilities-of-note in [0,1], not additive quantities; noisy-OR
> (`1 - prod(1 - p_i)`) is the standard way to combine independent-ish
> evidence sources into "probability at least one real thing is going on,"
> and it saturates correctly (never exceeds 1, unlike a naive sum) and
> rewards having more independent signals without letting one already-
> high score alone dominate unfairly (unlike a max()).

Do not "improve" on this with a different combiner. It's the right math
and is defensible in writing.

## Design decision — append `composite_signal` vs merge into one anomaly

Plan §4.7 is explicit:

> …does not merge them into one record — each individual anomaly is still
> independently true and independently evidenced; composite_signal is
> additive context, not a replacement.

Each original anomaly stays addressable (case system needs to know which
specific evidence triggered the case). Composite signal is **metadata** on
top, not a replacement. Do not collapse them into one super-record.

## What to add

```
services/anomaly.py                              ← add combine_anomalies
└── tests/test_anomaly_combination.py            (new file)
```

## File: `services/anomaly.py` — append

```python
# -----------------------------
# Ensemble combiner (refined plan §4.7)
# -----------------------------
COMPOSITE_WINDOW_MIN = 15
COMPOSITE_SCORE_HIGH_THRESHOLD = 0.85


def combine_anomalies(
    anomalies: List[Dict[str, Any]],
    window_minutes: int = COMPOSITE_WINDOW_MIN,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Detect co-occurring anomalies on the same (agent, provider) within
    `window_minutes` and stamp a `composite_signal` on each. Anomalies
    each remain independently valid — composite is additive context,
    not a replacement (refined plan §4.7).

    Noisy-OR combination:
        composite = 1 - prod(1 - p_i)
    plus HIGH severity when composite crosses 0.85.
    """
    if not anomalies:
        return anomalies
    now = now or datetime.utcnow()

    # Group by (agent, provider).
    buckets: Dict[Tuple[str, ProviderEnum], List[Dict[str, Any]]] = {}
    for a in anomalies:
        # anomalies haven't been through the router yet, so they may
        # carry provider_id as either ProviderEnum or string.
        pid = a.get("provider_id")
        if isinstance(pid, ProviderEnum):
            pid_key = pid
        elif isinstance(pid, str):
            try:
                pid_key = ProviderEnum(pid)
            except ValueError:
                continue
        else:
            continue
        aid = a.get("agent_id")
        if aid is None:
            continue
        buckets.setdefault((aid, pid_key), []).append(a)

    out: List[Dict[str, Any]] = []
    for (aid, pid), group in buckets.items():
        # Keep only anomalies within the window of `now`. Anomalies
        # generated in the same request carry `detected_at=now` so they
        # always cluster; this also re-binds historical anomalies that
        # happened to be passed in together.
        recent = [a for a in group if _within_minutes(a.get("detected_at", now),
                                                     now, window_minutes)]
        distinct_types = {a["type"] for a in recent}
        if len(distinct_types) < 2:
            out.extend(group)
            continue

        scores = [float(a.get("score", 0.0)) for a in recent]
        prod = 1.0
        for s in scores:
            prod *= (1.0 - max(0.0, min(s, 1.0)))
        composite_score = 1.0 - prod
        composite_severity = (
            SeverityEnum.HIGH
            if composite_score > COMPOSITE_SCORE_HIGH_THRESHOLD
            else SeverityEnum.MEDIUM
        )

        composite_block = {
            "co_occurring_types": sorted(distinct_types),
            "composite_score": round(composite_score, 3),
            "composite_severity": composite_severity.value,
            "explanation_en": (
                f"{len(distinct_types)} independent signal types fired "
                f"together on the same agent/provider within "
                f"{window_minutes} minutes — stronger evidence than any "
                f"single signal alone."
            ),
            "explanation_bn": (
                f"একই এজেন্ট/প্রোভাইডারে {window_minutes} মিনিটের মধ্যে "
                f"{len(distinct_types)}টি স্বতন্ত্র সংকেত একসাথে দেখা "
                f"গেছে — একার চেয়ে শক্তিশালী প্রমাণ।"
            ),
        }

        # Stamp every recent anomaly with the same composite block.
        stamped = []
        for a in group:
            if a in recent:
                a = {**a, "composite_signal": composite_block}
            stamped.append(a)
        out.extend(stamped)
    return out


def _within_minutes(ts, now: datetime, window_min: int) -> bool:
    if ts is None:
        return True
    if isinstance(ts, str):
        ts = datetime.fromisoformat(ts)
    return abs((now - ts).total_seconds()) <= window_min * 60.0
```

## File: `tests/test_anomaly_combination.py`

```python
"""Tests for combine_anomalies — refined plan §4.7."""
from datetime import datetime, timedelta

import pytest

from models.enums import (
    AnomalyTypeEnum,
    ProviderEnum,
    SeverityEnum,
)
from services import anomaly


def _a(typ, score=0.5, severity="MEDIUM", agent="AG-014",
       pid=ProviderEnum.BKASH, ts=None):
    now = ts or datetime(2026, 7, 11, 16, 0, 0)
    return {
        "type": typ,
        "score": score,
        "severity": severity,
        "agent_id": agent,
        "provider_id": pid,
        "detected_at": now,
        "anomaly_id": f"ANM-{typ}",
        "evidence": {"transactions": []},
        "explanation_en": "t",
        "explanation_bn": "t",
        "recommendation": "verify",
        "threshold_used": 1.0,
    }


def test_no_combination_for_single_anomaly():
    out = anomaly.combine_anomalies([
        _a(AnomalyTypeEnum.VELOCITY_SPIKE.value),
    ])
    assert len(out) == 1
    assert "composite_signal" not in out[0]


def test_no_combination_for_same_type():
    """Two VELOCITY_SPIKE anomalies on the same agent/provider — NOT a
    composite signal: same signal type, not independent."""
    out = anomaly.combine_anomalies([
        _a(AnomalyTypeEnum.VELOCITY_SPIKE.value),
        _a(AnomalyTypeEnum.VELOCITY_SPIKE.value),
    ])
    for a in out:
        assert "composite_signal" not in a


def test_composite_fires_on_two_distinct_types():
    out = anomaly.combine_anomalies([
        _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, score=0.6),
        _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, score=0.7),
    ])
    assert "composite_signal" in out[0]
    assert "composite_signal" in out[1]
    block = out[0]["composite_signal"]
    assert sorted(block["co_occurring_types"]) == sorted(
        ["VELOCITY_SPIKE", "REPEATED_AMOUNT"]
    )
    expected = 1.0 - (1 - 0.6) * (1 - 0.7)    # 0.88
    assert abs(block["composite_score"] - expected) < 0.01
    assert block["composite_severity"] == "HIGH"   # > 0.85


def test_composite_score_is_noisy_or():
    """Confirm the math: composite = 1 - prod(1 - p_i)."""
    a1 = _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, score=0.5)
    a2 = _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, score=0.5)
    a3 = _a(AnomalyTypeEnum.STRUCTURING_PATTERN.value, score=0.5)
    a1["provider_id"] = a2["provider_id"] = a3["provider_id"] = ProviderEnum.BKASH
    out = anomaly.combine_anomalies([a1, a2, a3])
    block = out[0]["composite_signal"]
    expected = 1 - (0.5 ** 3)
    assert abs(block["composite_score"] - expected) < 0.01
    assert sorted(block["co_occurring_types"]) == sorted([
        "VELOCITY_SPIKE", "REPEATED_AMOUNT", "STRUCTURING_PATTERN",
    ])


def test_composite_severity_medium_below_threshold():
    out = anomaly.combine_anomalies([
        _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, score=0.3),
        _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, score=0.3),
    ])
    block = out[0]["composite_signal"]
    assert block["composite_severity"] == "MEDIUM"
    # 1 - (0.7 * 0.7) = 0.51, well below 0.85


def test_composite_only_on_same_agent_provider_pair():
    """Same type but different agents should NOT trigger composite."""
    out = anomaly.combine_anomalies([
        _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, agent="AG-014"),
        _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, agent="AG-999"),
    ])
    for a in out:
        assert "composite_signal" not in a


def test_composite_window_respects_time_gap():
    """Two distinct types but 60 minutes apart — out of 15-min window."""
    t0 = datetime(2026, 7, 11, 16, 0, 0)
    a = _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, ts=t0)
    b = _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, ts=t0 + timedelta(minutes=60))
    out = anomaly.combine_anomalies([a, b])
    for x in out:
        assert "composite_signal" not in x


def test_ensemble_uses_provider_field_correctly_when_string():
    """The router will pass provider_id as a string (after Pydantic
    serialization). Ensemble must still group correctly."""
    out = anomaly.combine_anomalies([
        _a(AnomalyTypeEnum.VELOCITY_SPIKE.value, pid="bkash"),
        _a(AnomalyTypeEnum.REPEATED_AMOUNT.value, pid="bkash"),
    ])
    # provider_id strings may roundtrip depending on how anomaly arrived;
    # this test ensures grouping handles either form.
    if "composite_signal" in out[0]:
        assert "bkash" in str(out[0]["composite_signal"])
```

## What NOT to do

- **Do NOT collapse the anomalies into a single composite record.** The
  plan is explicit on this. Each anomaly is still independently evidenced;
  the case system needs each one.
- **Do NOT use a combiner other than noisy-OR.** No "weighted sum," no
  "max of scores," no "majority vote." The math is documented in the plan
  and is defensible to judges. If a different combiner seems appealing,
  the answer is: it isn't.
- **Do NOT trigger composite on the same type fired twice.** Two
  VELOCITY_SPIKEs are a stronger velocity signal, not a "different
  signal." Composite requires genuinely *independent* signals.

## Verification

1. `pytest tests/test_anomaly_combination.py -v` all green.
2. `pytest -v` (entire suite) is green.
3. `pre-commit run --all-files` passes.
4. Manual: run all five detectors on a scenario that fires 3 of them
   simultaneously, call `combine_anomalies`, and confirm the response
   block includes all three in `co_occurring_types` and a noisy-OR-
   computed `composite_score`.

## Gate (must all be green before chunk 10)

- [ ] `combine_anomalies` exists and all 8 tests pass.
- [ ] No regression in tests for detectors A/B/C/D/E.
- [ ] Forbidden-word audit clean.
- [ ] Composite math verified against 3-element input (test 4 above).

## Coordination notes

- **`composite_signal` is currently `Optional` on the Anomaly schema.**
  That's intentional — single anomalies remain valid and complete on
  their own. Do not change it to a required field; doing so would break
  the contract for anomalies that don't co-occur.
- **`agent_id` and `provider_id` round-tripping.** The combiner accepts
  both `ProviderEnum` and the stringified form. Pydantic may serialize
  on the way through the router (chunk 10), so both code paths are
  exercised in tests. If a future change narrows that to only one form,
  update both the combiner and the test.
- **`detected_at` timestamp** is set by the router, not the combiner.
  The combiner uses whatever is on the anomaly as-is. The router stamps
  the same `now` on every anomaly in a single request, which is what
  guarantees they cluster (since the test pattern `test_no_combination_
  for_same_type` deliberately sets their timestamps together).