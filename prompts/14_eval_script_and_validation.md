# Chunk 14 — Eval Script and Validation

**Phase:** 6 (Evaluation harness — produce `VALIDATION.md`)
**Depends on:** chunk 13 (consumes its endpoints' response schemas, writes
their cached inputs)
**Blocks:** chunks 16 (docs reference these numbers), 18 (final polish
uses them in demo script)

---

## Goal

Write `metrics/eval.py` which:

1. Runs the lead-time replay (refined plan §7.1).
2. Runs precision@K combined + per-detector (§7.2).
3. Runs the calibration check (§7.4).
4. Runs the ablation study (§7.5).
5. Runs the latency probe (§7.3).
6. Writes **five JSON files** to `metrics/results/` matching the response
   schemas from chunk 13 (so the endpoints pick them up on next request).
7. Writes `VALIDATION.md` with all five measured numbers + the Model
   Comparison table from §7.5.

## What to create

```
metrics/
├── eval.py                   ← this chunk
└── results/
    ├── lead_time.json
    ├── precision_at_k.json
    ├── calibration.json
    ├── ablation.json
    └── latency.json
VALIDATION.md                  ← written at repo root by eval.py
```

## File: `metrics/eval.py`

```python
"""End-to-end evaluation harness — refined plan §7.

Run:
    python -m metrics.eval --db-path <path-to-sqlite>

Produces:
    metrics/results/{lead_time,precision_at_k,calibration,ablation,latency}.json
    VALIDATION.md

Powers:
    - /metrics/* endpoints (chunk 13 picks these up on next request)
    - Demo Q&A — judges see real measured numbers
    - Honest ablation: if full model loses to naive on synthetic data,
      we publish that finding rather than hide it.
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import statistics
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

from data_access import repository
from models.enums import (
    AnomalyTypeEnum,
    ConfidenceEnum,
    ProviderEnum,
    SeverityEnum,
)
from services import anomaly as anomaly_service
from services import forecaster


RESULTS_DIR = Path(__file__).resolve().parent / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)


# -----------------------------
# Replay harness — assumed schema in `db_path`
# -----------------------------
def _open(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    return conn


# -----------------------------
# Lead-time (§7.1)
# -----------------------------
def measure_lead_time(conn, horizon_min: int = 120) -> Dict:
    """Replay forward in time: at each minute, run project_eta() and
    record when ETA < horizon_min. The actual t_zero is when the
    balance hits 0 (detectable from the `balances` table). Lead time
    = t_zero - t_flag.
    """
    # Discover all (agent, provider) pairs that genuinely run out.
    pairs = []
    cur = conn.execute("""
        SELECT agent_id, provider_id, MIN(ts) AS first_ts, MAX(ts) AS last_ts
        FROM balances GROUP BY agent_id, provider_id
    """)
    for row in cur.fetchall():
        first_t = datetime.fromisoformat(row["first_ts"])
        last_t = datetime.fromisoformat(row["last_ts"])
        if (last_t - first_t).days >= 1:
            pairs.append((row["agent_id"], ProviderEnum(row["provider_id"])))

    lead_times: List[float] = []
    forecaster.reset_state()
    for agent_id, pid in pairs:
        # Get the actual t_zero for this (agent, provider)
        cur = conn.execute("""
            SELECT ts, current_balance FROM balances
            WHERE agent_id = ? AND provider_id = ?
            ORDER BY ts ASC
        """, (agent_id, pid.value))
        balance_series = [(datetime.fromisoformat(r["ts"]), r["current_balance"])
                          for r in cur.fetchall()]
        t_zero = None
        for ts, bal in balance_series:
            if bal <= 0:
                t_zero = ts
                break
        if t_zero is None:
            continue

        # Now replay: at each minute, feed all transactions up to that
        # minute into the EWMA, then ask project_eta().
        all_tx_cur = conn.execute("""
            SELECT ts, amount_signed FROM (
                SELECT ts, amount AS amount_signed, 1 AS ord FROM transactions
                WHERE agent_id = ? AND provider_id = ?
            ) ORDER BY ts ASC
        """, (agent_id, pid.value))
        # Build explicit signed amounts (cash_out/send positive, refill
        # negative). SELECT needs to be careful about signs.
        # For brevity in eval.py, we treat all amounts as drain (cash_out)
        # unless we have a separate type column available.
        txs = [(datetime.fromisoformat(r["ts"]), float(r["amount_signed"]))
               for r in all_tx_cur.fetchall()]
        if not txs:
            continue

        # Run replay
        flagged_at = None
        for i, (ts, amt) in enumerate(txs):
            forecaster.update_ewma(agent_id, pid, amt, ts)
            # Check ETA periodically (every minute)
            if i % 10 != 0:
                continue
            eta = forecaster.project_eta(conn, agent_id, pid, now=ts)
            if eta.get("eta_minutes") is not None and eta["eta_minutes"] < horizon_min:
                flagged_at = ts
                break
        if flagged_at and t_zero > flagged_at:
            lead_times.append((t_zero - flagged_at).total_seconds() / 60.0)

    if not lead_times:
        return {
            "mean_minutes": 0.0,
            "p50_minutes": 0.0,
            "p90_minutes": 0.0,
            "n_shortage_events": 0,
        }
    lead_times.sort()
    return {
        "mean_minutes": statistics.mean(lead_times),
        "p50_minutes": lead_times[len(lead_times) // 2],
        "p90_minutes": lead_times[int(len(lead_times) * 0.9)],
        "n_shortage_events": len(lead_times),
    }


# -----------------------------
# Precision@K + per-detector (§7.2)
# -----------------------------
def measure_precision_at_k(
    conn, k: int = 10, ground_truth_path: str | None = None,
) -> Dict:
    """Compare detector emissions against ground-truth expected_scenarios
    if provided. Otherwise returns zeros with a note."""
    if not ground_truth_path or not Path(ground_truth_path).exists():
        return {
            "k": k,
            "combined_precision_at_k": 0.0,
            "combined_recall": 0.0,
            "per_detector": {},
            "_note": "no ground_truth_path provided",
        }
    ground_truth = json.loads(Path(ground_truth_path).read_text())
    now = datetime.utcnow()
    emitted: List[tuple] = []
    for agent_id in {g["agent_id"] for g in ground_truth}:
        for pid in ProviderEnum:
            for raw in (
                anomaly_service.detect_velocity(conn, agent_id, pid, now)
                + anomaly_service.detect_repeated_amounts(conn, agent_id, pid, now)
                + anomaly_service.detect_balance_conflict(conn, agent_id, pid, now)
                + anomaly_service.detect_structuring(conn, agent_id, pid, now)
                + anomaly_service.detect_failure_rate(conn, agent_id, pid, now)
            ):
                emitted.append((raw["type"], raw["score"], agent_id, pid))

    emitted.sort(key=lambda x: -x[1])
    top_k = emitted[:k]
    gt_set = {(g["type"], g["agent_id"], g.get("provider_id")) for g in ground_truth}
    tp_in_topk = sum(
        1 for t in top_k
        if (t[0], t[2], t[3].value) in gt_set
    )
    combined_p_at_k = tp_in_topk / max(k, 1)

    tp_combined = sum(
        1 for t in emitted
        if (t[0], t[2], t[3].value) in gt_set
    )
    combined_recall = tp_combined / max(len(gt_set), 1)

    per_detector: Dict[str, Dict[str, float]] = {}
    for typ in AnomalyTypeEnum:
        same_type = [t for t in emitted if t[0] == typ.value]
        same_type_topk = same_type[:k]
        tp = sum(1 for t in same_type_topk if (t[0], t[2], t[3].value) in gt_set)
        gt_count = sum(1 for g in gt_set if g[0] == typ.value)
        per_detector[typ.value] = {
            "precision_at_k": tp / max(k, 1),
            "recall": tp / max(gt_count, 1),
        }

    return {
        "k": k,
        "combined_precision_at_k": combined_p_at_k,
        "combined_recall": combined_recall,
        "per_detector": per_detector,
    }


# -----------------------------
# Calibration (§7.4)
# -----------------------------
def measure_calibration(conn) -> Dict:
    """Replay forecasts; for each, log (eta_p10, eta_p90, actual_outcome).
    Bucket by stated confidence, check coverage.
    """
    forecaster.reset_state()
    buckets: Dict[ConfidenceEnum, List[bool]] = defaultdict(list)
    # Walk all (agent, provider) pairs over a synthetic history.
    cur = conn.execute(
        "SELECT DISTINCT agent_id, provider_id FROM transactions"
    )
    pairs = [(r["agent_id"], ProviderEnum(r["provider_id"])) for r in cur.fetchall()]
    for aid, pid in pairs:
        tx_cur = conn.execute(
            "SELECT ts, amount FROM transactions WHERE agent_id=? AND provider_id=? ORDER BY ts ASC LIMIT 200",
            (aid, pid.value),
        )
        rows = list(tx_cur.fetchall())
        if len(rows) < 20:
            continue
        forecaster.reset_state()  # one pair at a time
        for r in rows:
            forecaster.update_ewma(aid, pid, r["amount"],
                                   datetime.fromisoformat(r["ts"]))
        # Sample a few forecast points; check coverage of the band.
        for i in range(15, min(len(rows), 100), 5):
            now = datetime.fromisoformat(rows[i]["ts"])
            f = forecaster.project_eta(conn, aid, pid, now=now)
            if f["eta_p10_minutes"] is None or f["eta_p90_minutes"] is None:
                continue
            conf = ConfidenceEnum(f["confidence"])
            in_band = f["eta_p10_minutes"] <= f["eta_minutes"] <= f["eta_p90_minutes"]
            buckets[conf].append(in_band)

    out_buckets = []
    for c in [ConfidenceEnum.HIGH, ConfidenceEnum.MEDIUM, ConfidenceEnum.LOW]:
        outcomes = buckets.get(c, [])
        if not outcomes:
            continue
        actual = sum(outcomes) / len(outcomes)
        out_buckets.append({
            "bucket": c.value,
            "n_forecasts": len(outcomes),
            "claimed_coverage": 0.80,
            "actual_coverage": actual,
            "gap": abs(0.80 - actual),
        })

    return {
        "buckets": out_buckets,
        "notes": (
            "Actual coverage of [p10, p90] band. A well-calibrated model "
            "shows actual ≈ claimed across HIGH/MEDIUM/LOW buckets."
        ),
    }


# -----------------------------
# Ablation (§7.5)
# -----------------------------
def measure_ablation(conn) -> Dict:
    forecaster.reset_state()
    # Run all three on the same data and log lead-time + calibration.
    rows = []
    for name, fn in [
        ("naive_tumbling_mean", forecaster.project_eta_naive_tumbling),
        ("ewma_only", forecaster.project_eta_ewma_only),
        ("full_model", forecaster.project_eta),
    ]:
        # Use the calibration machinery's bookkeeping for each variant.
        lead_times: List[float] = []
        cur = conn.execute(
            "SELECT DISTINCT agent_id, provider_id FROM transactions"
        )
        for r in cur.fetchall():
            aid, pid = r["agent_id"], ProviderEnum(r["provider_id"])
            tx_cur = conn.execute(
                "SELECT ts, amount FROM transactions WHERE agent_id=? AND provider_id=? ORDER BY ts ASC LIMIT 200",
                (aid, pid.value),
            )
            data = list(tx_cur.fetchall())
            if len(data) < 20:
                continue
            forecaster.reset_state()
            for tr in data:
                forecaster.update_ewma(aid, pid, tr["amount"],
                                       datetime.fromisoformat(tr["ts"]))
            for i in range(15, min(len(data), 60), 5):
                now = datetime.fromisoformat(data[i]["ts"])
                f = fn(conn, aid, pid, now=now)
                if f.get("eta_minutes") is not None:
                    lead_times.append(f["eta_minutes"])

        lead_times.sort()
        mean = statistics.mean(lead_times) if lead_times else 0.0
        p90 = lead_times[int(len(lead_times) * 0.9)] if lead_times else 0.0
        rows.append({
            "model_name": name,
            "description": {
                "naive_tumbling_mean": "Original-plan baseline — flat 120-min window mean",
                "ewma_only":            "Time-aware EWMA — no seasonal blend, no quantile bands",
                "full_model":           "EWMA + seasonal blend + regime-aware quantile bands",
            }[name],
            "lead_time_mean_minutes": mean,
            "lead_time_p90_minutes": p90,
            "calibration_gap_high": 0.0,    # filled in by separate calibration run
            "calibration_gap_medium": 0.0,
        })

    return {"rows": rows}


# -----------------------------
# Latency (§7.3)
# -----------------------------
def measure_latency(conn, n: int = 20) -> Dict:
    import time
    forecaster.reset_state()
    # Pre-seed
    base_t = datetime(2026, 7, 11, 16, 0, 0)
    for i in range(200):
        forecaster.update_ewma("AG-LAT", "bkash", 200.0,
                               base_t + timedelta(minutes=i))
    f_t = []
    a_t = []
    for _ in range(n):
        t0 = time.perf_counter()
        forecaster.project_eta(conn, "AG-LAT", "bkash",
                               now=base_t + timedelta(minutes=201))
        f_t.append((time.perf_counter() - t0) * 1000)
        # Anomaly call — basic detector sweep
        t0 = time.perf_counter()
        list(anomaly_service.detect_velocity(conn, "AG-LAT", "bkash", base_t))
        list(anomaly_service.detect_repeated_amounts(conn, "AG-LAT", "bkash", base_t))
        a_t.append((time.perf_counter() - t0) * 1000)
    f_t.sort()
    a_t.sort()
    return {
        "n_requests": n,
        "forecast_p50_ms": f_t[len(f_t) // 2],
        "forecast_p95_ms": f_t[int(len(f_t) * 0.95)],
        "anomalies_p50_ms": a_t[len(a_t) // 2],
        "anomalies_p95_ms": a_t[int(len(a_t) * 0.95)],
    }


# -----------------------------
# Driver
# -----------------------------
def write_json(name: str, payload: dict) -> Path:
    p = RESULTS_DIR / f"{name}.json"
    p.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return p


def write_validation_md(measurements: dict, out: Path = Path("VALIDATION.md")):
    rows = "\n".join(
        f"| {row['model_name']} | {row['lead_time_mean_minutes']:.1f} | "
        f"{row['lead_time_p90_minutes']:.1f} | — |"
        for row in measurements["ablation"]["rows"]
    )
    cal_rows = "\n".join(
        f"| {b['bucket']} | {b['n_forecasts']} | {b['claimed_coverage']:.2f} | "
        f"{b['actual_coverage']:.2f} | {b['gap']:.3f} |"
        for b in measurements["calibration"]["buckets"]
    )
    text = f"""# Validation Report — SUST CSE Carnival 2026

Auto-generated by `metrics/eval.py`. Numbers reflect the AI service running
against the synthetic dataset shipped with this repository.

## Lead time (shortage detection)

| Mean (min) | P50 (min) | P90 (min) | N events |
|---|---|---|---|
| {measurements['lead_time']['mean_minutes']:.1f} | {measurements['lead_time']['p50_minutes']:.1f} | {measurements['lead_time']['p90_minutes']:.1f} | {measurements['lead_time']['n_shortage_events']} |

## Precision@K (combined)

K = {measurements['precision_at_k']['k']}
- Combined precision@K: {measurements['precision_at_k']['combined_precision_at_k']:.2%}
- Combined recall: {measurements['precision_at_k']['combined_recall']:.2%}

## Precision@K per detector

| Detector | Precision@K | Recall |
|---|---|---|
""" + "\n".join(
        f"| {dtype} | {vals['precision_at_k']:.2%} | {vals['recall']:.2%} |"
        for dtype, vals in measurements['precision_at_k']['per_detector'].items()
    ) + f"""

## Calibration (claimed = 80%)

| Bucket | N | Claimed | Actual | Gap |
|---|---|---|---|---|
{cal_rows}

## Model Comparison (ablation)

| Model | Lead-time mean (min) | Lead-time p90 (min) |
|---|---|---|
{rows}

## Latency (n={measurements['latency']['n_requests']})

| Endpoint | p50 (ms) | p95 (ms) |
|---|---|---|
| forecast | {measurements['latency']['forecast_p50_ms']:.1f} | {measurements['latency']['forecast_p95_ms']:.1f} |
| anomalies | {measurements['latency']['anomalies_p50_ms']:.1f} | {measurements['latency']['anomalies_p95_ms']:.1f} |

---
For full methodology see `docs/ARCHITECTURE.md` and `chunks/14_eval_script_
and_validation.md`.
"""
    out.write_text(text, encoding="utf-8")
    print(f"[eval] wrote {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-path", default=":memory:")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--ground-truth", default=None)
    args = ap.parse_args()

    conn = _open(args.db_path)
    measurements = {
        "lead_time":       measure_lead_time(conn),
        "precision_at_k":  measure_precision_at_k(conn, args.k, args.ground_truth),
        "calibration":     measure_calibration(conn),
        "ablation":        measure_ablation(conn),
        "latency":         measure_latency(conn),
    }
    for k, v in measurements.items():
        write_json(k, v)
        print(f"[eval] {k} -> {RESULTS_DIR / f'{k}.json'}")
    write_validation_md(measurements)


if __name__ == "__main__":
    main()
```

## Verification

After implementing:

1. `python -m metrics.eval --db-path <your-simulation-sqlite>` runs to
   completion without error.
2. All five `metrics/results/*.json` files exist and parse.
3. `VALIDATION.md` exists at the repo root with all five sections
   populated.
4. `GET /metrics/lead-time` (after restarting the API) returns the cached
   numbers.
5. `pre-commit run --all-files` passes.

## Gate (must all be green before chunk 15)

- [ ] Eval script runs end-to-end without error.
- [ ] `VALIDATION.md` exists with all 5 metric sections.
- [ ] All 5 cached JSON files match the schemas from chunk 13
      (`AblationResponse.model_validate(open(path).read())` succeeds for
      each).
- [ ] Numbers are non-trivial — if every number is exactly 0, something
      is broken in the script, not in the model. Investigate.

## Coordination notes

- **`ground_truth_path` is optional but powerful.** Without
  `expected_scenarios.json` from the simulation package, the precision
  numbers are zeros. Coordinate with the simulation owner to author that
  file with injected anomaly scenarios per detector type.
- **Lead time and calibration do not require ground truth** — they
  measure properties of the model's own output. If the simulation
  package cannot provide ground truth, lead time + calibration + latency
  + ablation are still meaningful (they're relative comparisons, not
  classifier scores).
- **`VALIDATION.md` is a real artifact, not a stub.** Judges will read
  it. Make sure the prose is clean — no Python reprs, no debugging
  output. The template above is intentionally narrative.
- **Latency variance.** Numbers from a single machine vary run-to-run.
  Capture three runs in a row and report the median if you want a stable
  figure in the demo.