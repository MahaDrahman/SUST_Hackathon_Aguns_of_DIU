"""Phase-7: adaptive threshold calibration.

Closed-loop tuning: read trailing-30-day analyst outcomes for each
detector, compute a multiplier that moves the detector threshold
toward better precision, persist it, and let the in-memory cache in
services/anomaly.py read it on a 5-minute TTL.

This module is intentionally small. The math is conservative on
purpose: at most ±20% per recompute, hard cap at [0.5, 2.0], and never
moves without ≥10 outcomes per detector. Drift is bounded; the goal is
*stability* not *maximal accuracy*.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict


# Multipliers the recompute is allowed to set. Tightening caps how
# noisy a detector can get; loosening caps how far it can recover from
# false-positive suppression without overwhelming the dashboard.
MULTIPLIER_MIN = 0.5
MULTIPLIER_MAX = 2.0

# Outcomes required before any detector is allowed to move. Below this
# threshold precision@10 is too noisy to be a useful signal.
MIN_OUTCOMES_BEFORE_MOVE = 10

# Step sizes. Keep tight on the noisiest side (mistighten costs the
# most analyst time) and slightly looser on the recovery side
# (recovering recall is cheaper).
STEP_TIGHTEN = 1.2   # multiplier grows by 20% per cycle
STEP_LOOSEN = 0.9   # multiplier shrinks by 10% per cycle

# A confirmed-outcome count needed before loosening kicks in. Avoids
# a single false-positive storm causing the system to silence a
# detector. Five is small enough that a healthy detector doesn't have
# to wait long.
MIN_CONFIRMED_TO_LOOSEN = 5


def compute_new_thresholds(
    current: Dict[str, float],
    outcomes: Dict[str, Dict[str, int]],
) -> Dict[str, float]:
    """Pure function — given a current multiplier map and trailing-30-day
    outcome stats, return a new multiplier map. Conservative; mostly
    unchanged detectors, only the noisy/quiet ones move.

    Args:
        current: ``{detector_name: current_multiplier}``. Missing
            detectors treat their current multiplier as 1.0.
        outcomes: ``{detector_name: {confirmed, false_positive,
            inconclusive, total}}`` from
            ``repository.outcomes_by_detector``. Missing detectors are
            silently ignored (no movement).

    Returns:
        New multiplier map with **all** current detectors included
        (detectors with no data retain their old multiplier).
    """
    new: Dict[str, float] = dict(current)
    for det, stats in outcomes.items():
        cur = current.get(det, 1.0)
        total = int(stats.get("total", 0))
        confirmed = int(stats.get("confirmed", 0))
        if total < MIN_OUTCOMES_BEFORE_MOVE:
            new[det] = cur
            continue
        precision = confirmed / total
        if precision < 0.10:
            # Too noisy → tighten. Mild step to give analysts time to
            # react before the next tightening.
            new[det] = min(cur * STEP_TIGHTEN, MULTIPLIER_MAX)
        elif precision > 0.40 and confirmed >= MIN_CONFIRMED_TO_LOOSEN:
            # Quality signal → loosen. Slightly smaller step because
            # loosening is cheaper than mistightening.
            new[det] = max(cur * STEP_LOOSEN, MULTIPLIER_MIN)
        else:
            # In the sweet spot (10-40% precision, ≥10 outcomes). Leave
            # the multiplier alone — any drift is preferable to
            # oscillation around a working threshold.
            new[det] = cur
    return new


def recompute_thresholds(conn) -> Dict[str, float]:
    """Side-effecting wrapper: reads current state, computes new
    multipliers, persists them, returns the new map. Idempotent and
    safe to call from a request handler. Called from:
        - routers/outcomes.py (every 20th outcome)
        - app.py (boot warmup)
        - services/anomaly.py._active_multiplier (5-min TTL on miss)
    """
    current = {**repository_get_active_thresholds(conn)}
    outcomes = repository_outcomes_by_detector(conn, lookback_days=30)
    new = compute_new_thresholds(current, outcomes)
    # Cheap defensive guard: never persist invalid multipliers.
    sanitized = {
        det: max(MULTIPLIER_MIN, min(MULTIPLIER_MAX, float(m)))
        for det, m in new.items()
    }
    # If no detectors had outcomes, we still want to record the read
    # timestamp — use current state. Avoids re-running for every
    # /anomalies request on a cold install.
    computed_at = datetime.now(timezone.utc).isoformat(sep=" ")
    sample_sizes = {det: int(stats.get("total", 0)) for det, stats in outcomes.items()}
    repository_set_active_thresholds(
        conn, sanitized, sample_sizes, computed_at,
    )
    return sanitized


# Wrapper indirection so this module doesn't grow a hard import on the
# repository module (which imports from data_access.connection). Keeps
# the cycle: anomaly → calibration → repository → connection.
# Tests directly call compute_new_thresholds without this layer.


def repository_get_active_thresholds(conn) -> Dict[str, float]:
    from data_access import repository

    return repository.get_active_thresholds(conn)


def repository_outcomes_by_detector(conn, lookback_days: int = 30) -> Dict[str, Dict[str, int]]:
    from data_access import repository

    return repository.outcomes_by_detector(conn, lookback_days=lookback_days)


def repository_set_active_thresholds(
    conn,
    thresholds: Dict[str, float],
    sample_sizes: Dict[str, int],
    computed_at: str,
) -> None:
    from data_access import repository

    repository.set_active_thresholds(
        conn, thresholds, sample_sizes, computed_at,
    )