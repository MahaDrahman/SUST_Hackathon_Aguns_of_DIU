# Chunk 08 — Anomaly Detector E (Abnormal Failure Rate)

**Phase:** 4 (Anomaly detection — second of two new detectors)
**Depends on:** chunks 02 (schemas), 03 (data access with `status` column
support), 06 (uniform detector contract). **Hard coordination dependency:**
the `transactions.status` column must exist on the live DB before this
detector runs against real data.
**Blocks:** chunk 09 (ensemble needs it), chunk 10 (router), chunk 13
(metrics per-detector breakdown).

---

## Goal

Add **abnormal failure rate** detection per refined plan §4.5. Pure
`status`-driven: counts `failed` + `declined` transactions in a short
window and compares to the same-hour-of-day trailing-week baseline.

## Why this detector

A spike in failed/declined transactions is a distinct signal from a
spike in successful ones. Importantly for the **coordination pillar** of
the challenge: a high failure rate localized to one provider often means
a *provider-side* problem (outage, API issue), not an agent-side or
customer-side one. This changes who should own the resulting case.

The plan (§4.5 coordination note) deliberately routes this detector's
`recommendation` toward "review" rather than "monitor," and the Bangla
template explicitly suggests the case likely belongs with provider
operations. The Node.js side may use the `type` field to branch on
case-assignment — that branching lives in their code, not here.

## Hard prerequisite

The `transactions` table needs a `status` column with values:
`"success" | "failed" | "declined"` (defined in chunk 03's `SCHEMA_SQL`).

If the **live production data** (from the `simulation/` package) does
NOT have this column, **stop and coordinate with the simulation owner
before continuing**. This detector will silently produce no anomalies on
data that lacks `status`, which masks the missing-schema problem and is
exactly the failure mode the plan warns against. Add the column to the
generator first.

## What to add

```
services/anomaly.py                   ← add detect_failure_rate
└── tests/test_anomaly_e_failure_rate.py   (new file)
```

## File: `services/anomaly.py` — append

```python
# -----------------------------
# Detector E — Abnormal failure rate (refined plan §4.5)
# -----------------------------
FAILURE_WINDOW_MIN = 15
FAILURE_BASELINE_DAYS = 7
MIN_SAMPLE_FOR_RATE = 10
MIN_BASELINE_RATE = 0.02          # floor at 2% to avoid div-by-near-zero
FAILURE_RATE_THRESHOLD = 2.5      # current / baseline ratio to fire
FAILURE_RATIO_HIGH = 4.0          # >= 4x -> HIGH severity
FAILURE_RATIO_NORMALIZER = 5.0    # score = min(ratio / 5.0, 1.0)


def detect_failure_rate(
    conn, agent_id: str, provider_id: ProviderEnum, now: datetime,
) -> List[Dict[str, Any]]:
    """Provider-side failure spike. Coordinated handoff recommendation
    (see §4.5 / §6.2 routing_provider_ops template) — Node.js decides
    which team owns the resulting case; this detector only signals that
    the signal looks provider-side."""
    baseline_rows = repository.transactions_in_hour_bucket(
        conn, agent_id, provider_id, now.hour, FAILURE_BASELINE_DAYS,
    )
    if len(baseline_rows) < MIN_SAMPLE_FOR_RATE:
        return []    # insufficient sample — quiet

    baseline_failures = sum(
        1 for r in baseline_rows if r["status"] in ("failed", "declined")
    )
    baseline_failure_rate = baseline_failures / len(baseline_rows)

    current_rows = repository.recent_transactions(
        conn, agent_id, provider_id,
        now - timedelta(minutes=FAILURE_WINDOW_MIN),
    )
    if len(current_rows) < MIN_SAMPLE_FOR_RATE:
        return []    # insufficient sample — quiet

    current_failures = sum(
        1 for r in current_rows if r["status"] in ("failed", "declined")
    )
    current_failure_rate = current_failures / len(current_rows)

    ratio = current_failure_rate / max(baseline_failure_rate, MIN_BASELINE_RATE)
    if ratio <= FAILURE_RATE_THRESHOLD:
        return []

    severity = (SeverityEnum.HIGH
                if ratio > FAILURE_RATIO_HIGH
                else SeverityEnum.MEDIUM)
    score = min(ratio / FAILURE_RATIO_NORMALIZER, 1.0)

    failed_ids = [r["tx_id"] for r in current_rows
                  if r["status"] in ("failed", "declined")]

    return [{
        "type": AnomalyTypeEnum.ABNORMAL_FAILURE_RATE.value,
        "severity": severity.value,
        "score": score,
        "threshold_used": float(FAILURE_RATE_THRESHOLD),
        "evidence": {
            "transactions": [_tx_ref(r) for r in current_rows
                              if r["status"] in ("failed", "declined")],
            "current_failure_rate": current_failure_rate,
            "baseline_failure_rate": baseline_failure_rate,
            "ratio": ratio,
            "window_minutes": FAILURE_WINDOW_MIN,
            "sample_count": len(current_rows),
            "failed_tx_ids": failed_ids,
        },
        "explanation_en": (
            f"Failure rate is {ratio:.1f}× higher than usual for this hour."
        ),
        "explanation_bn": (
            f"গত {FAILURE_WINDOW_MIN} মিনিটে ব্যর্থ লেনদেনের হার "
            f"স্বাভাবিকের তুলনায় {ratio:.1f} গুণ বেশি।"
        ),
        "recommendation": RecommendationEnum.REQUIRES_REVIEW.value,
    }]
```

## File: `tests/test_anomaly_e_failure_rate.py`

```python
"""Tests for detector E — abnormal failure rate."""
from datetime import datetime, timedelta

import pytest

from models.enums import ProviderEnum, SeverityEnum
from services import anomaly


def _insert_tx(db, tx_id, ts, status, amount=100.0):
    db.execute(
        "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (tx_id, "AG-014", "bkash", ts.isoformat(sep=" "),
         "cash_out", amount, f"H-{tx_id}", status),
    )


def test_failure_rate_fires_on_spike(seeded_db):
    """Baseline: 100 txs at 5% failure over the last 7 days.
    Current:  20 txs at 40% failure.
    Expected ratio = 0.4 / 0.05 = 8x  → fires HIGH."""
    base = datetime(2026, 7, 4, 16, 0, 0)
    # Baseline rows
    for i in range(95):
        _insert_tx(seeded_db, f"b-ok-{i}", base + timedelta(minutes=i),
                   "success")
    for i in range(5):
        _insert_tx(seeded_db, f"b-fail-{i}",
                   base + timedelta(minutes=95 + i), "failed")
    # Current window rows
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(12):
        _insert_tx(seeded_db, f"c-ok-{i}",
                   now - timedelta(minutes=10) + timedelta(seconds=i * 30),
                   "success")
    for i in range(8):
        _insert_tx(seeded_db, f"c-fail-{i}",
                   now - timedelta(minutes=10) + timedelta(seconds=(12 + i) * 30),
                   "failed")
    out = anomaly.detect_failure_rate(seeded_db, "AG-014",
                                       ProviderEnum.BKASH, now)
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "ABNORMAL_FAILURE_RATE"
    assert a["severity"] == "HIGH"
    assert a["evidence"]["ratio"] > 4.0
    assert a["recommendation"] == "requires_review"
    assert len(a["evidence"]["failed_tx_ids"]) == 8


def test_failure_rate_quiet_on_normal_failure_ratio(seeded_db):
    """Baseline 5% failure, current 6% failure. ratio = 1.2 < 2.5."""
    base = datetime(2026, 7, 4, 16, 0, 0)
    for i in range(95):
        _insert_tx(seeded_db, f"n-ok-{i}", base + timedelta(minutes=i),
                   "success")
    for i in range(5):
        _insert_tx(seeded_db, f"n-fail-{i}",
                   base + timedelta(minutes=95 + i), "failed")
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(19):
        _insert_tx(seeded_db, f"n-c-ok-{i}",
                   now - timedelta(minutes=10) + timedelta(seconds=i * 20),
                   "success")
    _insert_tx(seeded_db, "n-c-fail-0",
               now - timedelta(minutes=1), "failed")
    out = anomaly.detect_failure_rate(seeded_db, "AG-014",
                                       ProviderEnum.BKASH, now)
    assert out == []


def test_failure_rate_quiet_on_insufficient_sample(seeded_db):
    """Fewer than MIN_SAMPLE_FOR_RATE rows in the current window — do
    not emit (noisy small-sample rates are misleading)."""
    base = datetime(2026, 7, 4, 16, 0, 0)
    for i in range(40):
        _insert_tx(seeded_db, f"q-b-{i}", base + timedelta(minutes=i),
                   "success")
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(3):   # way below MIN_SAMPLE_FOR_RATE = 10
        _insert_tx(seeded_db, f"q-c-{i}",
                   now - timedelta(minutes=10) + timedelta(seconds=i * 60),
                   "failed")
    out = anomaly.detect_failure_rate(seeded_db, "AG-014",
                                       ProviderEnum.BKASH, now)
    assert out == []


def test_failure_rate_handles_clean_baseline_floor(seeded_db):
    """Baseline has 0% failure (some lucky network). Ratio would be
    infinite — floor it at MIN_BASELINE_RATE so the detector still
    fires reasonably instead of dividing by zero."""
    base = datetime(2026, 7, 4, 16, 0, 0)
    for i in range(50):
        _insert_tx(seeded_db, f"z-b-{i}", base + timedelta(minutes=i),
                   "success")
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(15):
        _insert_tx(seeded_db, f"z-c-ok-{i}",
                   now - timedelta(minutes=10) + timedelta(seconds=i * 20),
                   "success")
    for i in range(5):
        _insert_tx(seeded_db, f"z-c-fail-{i}",
                   now - timedelta(minutes=10) + timedelta(seconds=(15 + i) * 20),
                   "failed")
    out = anomaly.detect_failure_rate(seeded_db, "AG-014",
                                       ProviderEnum.BKASH, now)
    # 5/20 = 25% current, baseline floored at MIN_BASELINE_RATE = 2%,
    # ratio = 12.5 -> fires HIGH
    assert len(out) == 1
    assert out[0]["severity"] == "HIGH"


def test_failure_rate_output_passes_pydantic_schema(seeded_db):
    from models.schemas import Anomaly
    base = datetime(2026, 7, 4, 16, 0, 0)
    for i in range(95):
        _insert_tx(seeded_db, f"p-b-{i}", base + timedelta(minutes=i),
                   "success")
    for i in range(5):
        _insert_tx(seeded_db, f"p-fail-{i}",
                   base + timedelta(minutes=95 + i), "failed")
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(10):
        _insert_tx(seeded_db, f"p-c-ok-{i}",
                   now - timedelta(minutes=10) + timedelta(seconds=i * 30),
                   "success")
    for i in range(10):
        _insert_tx(seeded_db, f"p-c-fail-{i}",
                   now - timedelta(minutes=10) + timedelta(seconds=(10 + i) * 30),
                   "failed")
    out = anomaly.detect_failure_rate(seeded_db, "AG-014",
                                       ProviderEnum.BKASH, now)
    a = Anomaly.model_validate({
        **out[0],
        "anomaly_id": "ANM-TEST-002",
        "agent_id": "AG-014",
        "provider_id": ProviderEnum.BKASH,
        "advisory_only": True,
        "detected_at": now,
    })
    assert a.advisory_only is True
    assert a.recommendation.value == "requires_review"
```

## What NOT to do

- **Do NOT mark this detector as fraud-adjacent.** A failure rate spike
  may be a provider outage. The advisory language stays soft. The pre-
  commit hook catches any drift.
- **Do NOT tighten `MIN_SAMPLE_FOR_RATE` below 10.** The plan's value is
  chosen to suppress noisy small-sample rates. A junior reviewer looking
  at "no anomalies with only 3 transactions" is correct — that's the
  point.
- **Do NOT call out to provider APIs in real time.** This is purely a
  query against the local `transactions` table. Real-time provider
  connectivity is out of scope.

## Verification

1. `pytest tests/test_anomaly_e_failure_rate.py -v` all green.
2. `pytest -v` (entire suite) is green.
3. **Mandatory:** manually verify the live `transactions` table actually
   has rows with `status='failed'` and `status='declined'` in the
   simulation dataset. If it doesn't, this detector will always return
   `[]` and the demo will silently show no abnormal-failure-rate
   anomalies — coordinate with the simulation owner first.
4. `pre-commit run --all-files` passes.

## Gate (must all be green before chunk 09)

- [ ] Detector E exists and all four tests above pass.
- [ ] Live `transactions.status` is populated in the demo data (not
      just the test fixture).
- [ ] No regression in detectors A/B/C/D.
- [ ] Forbidden-word audit clean.

## Coordination notes

- **Case-routing handoff:** this detector's recommendation is
  `"requires_review"` — the same as Detector C's balance conflict. The
  Node.js case-assignment logic may want to look at `anomaly.type` to
  branch this one toward provider operations (per the §4.5 coordination
  note). That branching belongs in Node.js, not here. Flag it to the
  Node.js teammate when handing off this chunk.
- **`status` column schema change:** if you (or the simulation owner)
  are adding the column right now, default value matters:
  `'success'` for existing rows is right. Adding a NOT NULL constraint
  with no default will fail the migration on any pre-existing DB; add
  the column with a default of `'success'` to avoid that.
- **`declined` vs `failed`** — both count as non-success. If the
  simulation uses different terminology (e.g. `error`, `cancelled`),
  update this detector's filter set *and* the simulation generator
  output together.