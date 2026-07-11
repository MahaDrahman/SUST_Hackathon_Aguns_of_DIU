# Chunk 07 — Anomaly Detector D (Structuring / Splitting)

**Phase:** 4 (Anomaly detection — new detector)
**Depends on:** chunk 06 (uniform detector contract, `services/anomaly.py`)
**Blocks:** chunk 09 (ensemble), chunk 10 (router), chunk 13 (precision@K
per-detector breakdown)
**Critical coordination:** Does NOT depend on the new `transactions.status`
column (only D and E are both "new"; only E actually needs the column).

---

## Goal

Add **structuring / splitting** detection to `services/anomaly.py` per
refined plan §4.4. The signature is the same shape as detectors A/B/C:
`detect_structuring(conn, agent_id, provider_id, now) -> List[Dict]`.

## Why this detector (recap from the plan)

Structuring — breaking a large amount into smaller transactions to stay
under a review threshold — is one of the most commonly cited real-world
evasion patterns and is named explicitly in the problem statement's list
of candidate categories. It is also cheap to compute and produces evidence
visually distinct from the repeated-amount detector (many *different*
small amounts converging on one counterparty, rather than many
*identical* amounts).

The softest recommendation tier (`"unusual"`) is deliberate: the base
rate of legitimate small, frequent transfers (e.g. installment payments
from a regular customer) is unknown from synthetic data alone. This false-
positive mode is documented in `chunks/16_responsible_design_and_docs.md`
(which becomes `RESPONSIBLE_DESIGN.md`).

## What to add

Append to `services/anomaly.py` (the same file from chunk 06):

```
services/anomaly.py               ← added below detectors A/B/C
└── tests/test_anomaly_d_structuring.py   (new file)
```

## File: `services/anomaly.py` — add the following at the bottom

```python
# -----------------------------
# Detector D — Structuring / splitting (refined plan §4.4)
# -----------------------------
STRUCTURING_WINDOW_MIN = 15
MIN_STRUCTURING_COUNT = 4
STRUCTURING_ATTENTION_THRESHOLD = 25_000.0   # BDT
STRUCTURING_HIGH_TOTAL_MULTIPLIER = 2.0    # >= 2x threshold => HIGH severity


def detect_structuring(
    conn, agent_id: str, provider_id: ProviderEnum, now: datetime,
) -> List[Dict[str, Any]]:
    """Several small cash_out / send transactions to one account, each
    below the attention threshold but summing above it within the
    window.

    Note: this is the one detector where we expect a non-trivial false-
    positive rate from legitimate installment-paying customers. The
    recommendation is therefore the SOFTEST tier ("unusual"), not
    "requires_review". The distinction is documented in
    RESPONSIBLE_DESIGN.md.
    """
    txs = repository.recent_transactions(
        conn, agent_id, provider_id,
        now - timedelta(minutes=STRUCTURING_WINDOW_MIN),
    )
    relevant = [t for t in txs if t["type"] in ("cash_out", "send")]
    if not relevant:
        return []

    by_account: Dict[str, List[Dict]] = defaultdict(list)
    for t in relevant:
        by_account[t["account_hash"]].append(t)

    anomalies = []
    for account_hash, group in by_account.items():
        if len(group) < MIN_STRUCTURING_COUNT:
            continue
        total = sum(t["amount"] for t in group)
        avg_amount = total / len(group)

        # The signature of structuring: each piece is *individually*
        # below the attention threshold, but the total exceeds it.
        if avg_amount >= STRUCTURING_ATTENTION_THRESHOLD:
            continue
        if total < STRUCTURING_ATTENTION_THRESHOLD:
            continue

        severity = (SeverityEnum.HIGH
                    if total >= STRUCTURING_HIGH_TOTAL_MULTIPLIER * STRUCTURING_ATTENTION_THRESHOLD
                    else SeverityEnum.MEDIUM)
        score = min(total / (STRUCTURING_HIGH_TOTAL_MULTIPLIER *
                             STRUCTURING_ATTENTION_THRESHOLD), 1.0)

        anomalies.append({
            "type": AnomalyTypeEnum.STRUCTURING_PATTERN.value,
            "severity": severity.value,
            "score": score,
            "threshold_used": float(STRUCTURING_ATTENTION_THRESHOLD),
            "evidence": {
                "transactions": [_tx_ref(t) for t in group],
                "account_hash": account_hash,
                "count": len(group),
                "total_amount": total,
                "avg_amount": avg_amount,
                "attention_threshold_bdt": STRUCTURING_ATTENTION_THRESHOLD,
                "window_minutes": STRUCTURING_WINDOW_MIN,
            },
            "explanation_en": (
                f"{len(group)} small transactions totaling "
                f"{total:,.0f} BDT from one account in "
                f"{STRUCTURING_WINDOW_MIN} minutes."
            ),
            "explanation_bn": (
                f"একই অ্যাকাউন্ট থেকে {STRUCTURING_WINDOW_MIN} মিনিটে "
                f"{len(group)}টি ছোট লেনদেনে মোট {total:,.0f} টাকা।"
            ),
            # Deliberately the softest tier — see RESPONSIBLE_DESIGN.md
            "recommendation": RecommendationEnum.UNUSUAL.value,
        })
    return anomalies
```

## File: `tests/test_anomaly_d_structuring.py`

```python
"""Tests for detector D — structuring / splitting."""
from datetime import datetime, timedelta

import pytest

from data_access import repository
from models.enums import ProviderEnum, SeverityEnum
from services import anomaly


def test_structuring_fires_on_split_above_threshold(seeded_db):
    """5 transactions of 6000 BDT each = 30k total, each below 25k.
    Fires."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(5):
        seeded_db.execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (f"T-struct-{i}", "AG-014", "bkash",
             (now - timedelta(minutes=10) + timedelta(seconds=i * 30)).isoformat(sep=" "),
             "cash_out", 6000.0, "H-shared", "success"),
        )
    out = anomaly.detect_structuring(seeded_db, "AG-014",
                                       ProviderEnum.BKASH, now)
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "STRUCTURING_PATTERN"
    assert a["evidence"]["count"] == 5
    assert a["evidence"]["total_amount"] == 30000.0
    assert a["recommendation"] == "unusual"   # softest tier (intentional)


def test_structuring_does_not_fire_on_single_large_tx(seeded_db):
    """One transaction of 30,000 BDT (= above attention threshold by itself)
    is NOT structuring — it's just a single large transaction."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    seeded_db.execute(
        "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("T-big", "AG-014", "bkash",
         (now - timedelta(minutes=5)).isoformat(sep=" "),
         "cash_out", 30000.0, "H-big", "success"),
    )
    out = anomaly.detect_structuring(seeded_db, "AG-014",
                                       ProviderEnum.BKASH, now)
    assert out == []


def test_structuring_does_not_fire_below_threshold_total(seeded_db):
    """4 transactions of 3000 BDT = 12k total, below attention threshold.
    Quiet — legitimate repeat-customer behavior."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(4):
        seeded_db.execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (f"T-small-{i}", "AG-014", "bkash",
             (now - timedelta(minutes=10) + timedelta(seconds=i * 30)).isoformat(sep=" "),
             "cash_out", 3000.0, "H-shop", "success"),
        )
    out = anomaly.detect_structuring(seeded_db, "AG-014",
                                       ProviderEnum.BKASH, now)
    assert out == []


def test_structuring_only_considers_cash_out_and_send(seeded_db):
    """Refills (cash_in / refill) are not structuring — legitimate
    topups shouldn't trigger this pattern."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(5):
        seeded_db.execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (f"T-refill-{i}", "AG-014", "bkash",
             (now - timedelta(minutes=10) + timedelta(seconds=i * 30)).isoformat(sep=" "),
             "refill", 6000.0, "H-refill", "success"),
        )
    out = anomaly.detect_structuring(seeded_db, "AG-014",
                                       ProviderEnum.BKASH, now)
    assert out == []


def test_structuring_severity_escalates_at_high_total(seeded_db):
    """10 transactions of 6000 = 60k total (>= 2x threshold) → HIGH severity."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(10):
        seeded_db.execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (f"T-high-{i}", "AG-014", "bkash",
             (now - timedelta(minutes=14) + timedelta(seconds=i * 60)).isoformat(sep=" "),
             "cash_out", 6000.0, "H-many", "success"),
        )
    out = anomaly.detect_structuring(seeded_db, "AG-014",
                                       ProviderEnum.BKASH, now)
    assert len(out) == 1
    assert out[0]["severity"] == "HIGH"


def test_structuring_output_passes_pydantic_schema(seeded_db):
    from models.schemas import Anomaly
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(5):
        seeded_db.execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (f"T-s-{i}", "AG-014", "bkash",
             (now - timedelta(minutes=10) + timedelta(seconds=i * 30)).isoformat(sep=" "),
             "cash_out", 6000.0, "H-shared", "success"),
        )
    out = anomaly.detect_structuring(seeded_db, "AG-014",
                                       ProviderEnum.BKASH, now)
    a = Anomaly.model_validate({
        **out[0],
        "anomaly_id": "ANM-TEST-001",
        "agent_id": "AG-014",
        "provider_id": ProviderEnum.BKASH,
        "advisory_only": True,
        "detected_at": now,
    })
    assert a.advisory_only is True
    assert a.recommendation.value == "unusual"
```

## What NOT to do

- **Don't fold structuring into the repeated-amounts detector.** They
  look superficially similar but answer different questions and have
  different evidence shapes. The plan deliberately keeps them separate.
- **Don't strengthen the recommendation tier.** `"unusual"` is the right
  call given the false-positive risk. The plan (§4.4 final paragraph)
  is explicit on this; do not rationalize a stricter tier here.
- **Don't add a new `account_hash`-level database index.** The volume of
  `transactions` rows is small enough to scan in this chunk. Add indexing
  only if profiler data shows a problem.

## Verification

1. `pytest tests/test_anomaly_d_structuring.py -v` all green.
2. `pytest tests/test_anomaly_abc.py -v` still green (no regression).
3. `pre-commit run --all-files` passes.
4. Manual: copy one of the test transactions into a known scenario JSON;
   run the detector against it; verify the Bangla explanation string
   renders correctly (chunk 12's templates unit tests cover this end-to-
   end; this chunk is only responsible for the detector logic itself).
5. The `advisory_only` test confirms the schema invariant reaches all the
   way through the detector contract.

## Gate (must all be green before chunk 08)

- [ ] `detect_structuring` exists in `services/anomaly.py`.
- [ ] All five tests above pass.
- [ ] `pytest -v` (entire suite) is green.
- [ ] Forbidden-word audit (the static check inside
      `test_anomaly_abc.py`) still passes for the full `services/anomaly.py`
      content — re-run after the additions.

## Coordination notes

- **The `account_hash` field comes from the simulation schema.** If the
  simulation generator never tags a transaction with `account_hash`, this
  detector cannot work. Confirm this column exists in chunk 03's
  `SCHEMA_SQL` (it does — the table includes `account_hash TEXT NOT NULL`).
  If simulation is later changed to drop the column, raise the missing-
  schema issue before changing the detector.
- **`recommendation: unusual` is intentional.** A junior reviewer might
  look at this and ask "why doesn't this require review?" The honest
  answer — that the false-positive rate is structurally elevated because
  we cannot distinguish legit installments from structured evasion on
  synthetic data — is documented in chunk 16 (`RESPONSIBLE_DESIGN.md`).
  Do not "fix" this without the documentation work.
- **The `Bangla` string here uses Unicode characters directly.** That's
  correct; Bangla UTF-8 in Python source files is standard. Verify in
  the final Bangla render test that this template displays in Noto Sans
  Bengali (chunk 12 covers that).
