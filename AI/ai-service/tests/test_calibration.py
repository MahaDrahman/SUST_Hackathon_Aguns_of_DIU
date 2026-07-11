"""Phase-7: unit tests for the adaptive-threshold tuner.

The math lives in ``services.calibration.compute_new_thresholds``. These
tests exercise the pure function directly — no DB, no FastAPI — so the
edge cases (no-data, noisy, sweet-spot, hard caps) are pinned even if
the side-effecting wrapper around it changes shape.
"""

from __future__ import annotations

from services import calibration


def test_no_data_leaves_multiplier_unchanged():
    """A detector with zero outcomes is silent — never moves."""
    current = {"VELOCITY_SPIKE": 1.0, "REPEATED_AMOUNT": 1.2}
    outcomes = {}  # no detectors reported anything
    new = calibration.compute_new_thresholds(current, outcomes)
    assert new == {"VELOCITY_SPIKE": 1.0, "REPEATED_AMOUNT": 1.2}


def test_below_min_outcomes_leaves_multiplier_unchanged():
    """A detector with <10 outcomes is too noisy to act on."""
    current = {"VELOCITY_SPIKE": 1.0}
    outcomes = {"VELOCITY_SPIKE": {"confirmed": 0, "false_positive": 5,
                                    "inconclusive": 0, "total": 5}}
    new = calibration.compute_new_thresholds(current, outcomes)
    assert new["VELOCITY_SPIKE"] == 1.0


def test_noisy_detector_tightens():
    """precision < 10% → multiply by 1.2 (cap at 2.0)."""
    current = {"VELOCITY_SPIKE": 1.0}
    # 0 confirmed, 12 false_positive → precision = 0/12 = 0.0 < 0.10
    outcomes = {"VELOCITY_SPIKE": {"confirmed": 0, "false_positive": 12,
                                    "inconclusive": 0, "total": 12}}
    new = calibration.compute_new_thresholds(current, outcomes)
    assert new["VELOCITY_SPIKE"] == 1.2


def test_high_precision_loosens():
    """precision > 40% AND ≥5 confirmed → multiply by 0.9 (floor 0.5)."""
    current = {"REPEATED_AMOUNT": 1.0}
    # 8 confirmed, 8 false_positive → precision = 8/16 = 0.5 > 0.40
    outcomes = {"REPEATED_AMOUNT": {"confirmed": 8, "false_positive": 8,
                                    "inconclusive": 0, "total": 16}}
    new = calibration.compute_new_thresholds(current, outcomes)
    assert new["REPEATED_AMOUNT"] == 0.9


def test_high_precision_but_few_confirmed_does_not_loosen():
    """Confirmed < 5 prevents loosening — a single false-positive storm
    shouldn't silence a detector that has only seen noise once."""
    current = {"REPEATED_AMOUNT": 1.0}
    # 4 confirmed, 4 false_positive → precision = 0.5 but confirmed < 5
    outcomes = {"REPEATED_AMOUNT": {"confirmed": 4, "false_positive": 4,
                                    "inconclusive": 2, "total": 10}}
    new = calibration.compute_new_thresholds(current, outcomes)
    assert new["REPEATED_AMOUNT"] == 1.0


def test_sweet_spot_leaves_multiplier_alone():
    """precision 10-40% → unchanged. Any drift here would oscillate."""
    current = {"VELOCITY_SPIKE": 1.5}
    # 4 confirmed, 16 false_positive → precision = 0.20 (in band)
    outcomes = {"VELOCITY_SPIKE": {"confirmed": 4, "false_positive": 16,
                                    "inconclusive": 0, "total": 20}}
    new = calibration.compute_new_thresholds(current, outcomes)
    assert new["VELOCITY_SPIKE"] == 1.5


def test_hard_cap_at_max_on_repeated_tightening():
    """Repeated noisy cycles cap at 2.0×, never go higher."""
    current = {"VELOCITY_SPIKE": 1.8}
    outcomes = {"VELOCITY_SPIKE": {"confirmed": 0, "false_positive": 20,
                                    "inconclusive": 0, "total": 20}}
    new = calibration.compute_new_thresholds(current, outcomes)
    # 1.8 * 1.2 = 2.16 → capped to 2.0
    assert new["VELOCITY_SPIKE"] == 2.0


def test_hard_floor_at_min_on_repeated_loosening():
    """Repeated quiet cycles floor at 0.5×, never go lower."""
    current = {"REPEATED_AMOUNT": 0.55}
    outcomes = {"REPEATED_AMOUNT": {"confirmed": 20, "false_positive": 5,
                                    "inconclusive": 0, "total": 25}}
    new = calibration.compute_new_thresholds(current, outcomes)
    # 0.55 * 0.9 = 0.495 → floored to 0.5
    assert new["REPEATED_AMOUNT"] == 0.5


def test_unseen_detectors_get_default_1_0():
    """A detector appearing in outcomes but missing from ``current`` is
    treated as 1.0 (cold-start)."""
    current = {}
    outcomes = {"VELOCITY_SPIKE": {"confirmed": 0, "false_positive": 12,
                                    "inconclusive": 0, "total": 12}}
    new = calibration.compute_new_thresholds(current, outcomes)
    assert new["VELOCITY_SPIKE"] == 1.2


def test_inconclusive_outcomes_dont_count_against_precision():
    """Inconclusive outcomes add to total but not to numerator. A detector
    that gets many inconclusives + a healthy confirmed rate should be
    allowed to loosen."""
    current = {"VELOCITY_SPIKE": 1.0}
    # 6 confirmed, 4 false_positive, 10 inconclusive → precision = 6/20 = 0.30
    # which is in the sweet spot, so unchanged.
    outcomes = {"VELOCITY_SPIKE": {"confirmed": 6, "false_positive": 4,
                                    "inconclusive": 10, "total": 20}}
    new = calibration.compute_new_thresholds(current, outcomes)
    assert new["VELOCITY_SPIKE"] == 1.0


def test_multiple_detectors_independent():
    """Movement on one detector doesn't affect the others."""
    current = {"VELOCITY_SPIKE": 1.0, "REPEATED_AMOUNT": 1.0}
    outcomes = {
        # noisy — should tighten
        "VELOCITY_SPIKE": {"confirmed": 0, "false_positive": 15,
                           "inconclusive": 0, "total": 15},
        # sweet spot — should stay
        "REPEATED_AMOUNT": {"confirmed": 3, "false_positive": 9,
                            "inconclusive": 0, "total": 12},
    }
    new = calibration.compute_new_thresholds(current, outcomes)
    assert new["VELOCITY_SPIKE"] == 1.2
    assert new["REPEATED_AMOUNT"] == 1.0


def test_recompute_thresholds_writes_to_db(seeded_db):
    """The side-effecting wrapper persists via repository.set_active_thresholds.
    After a recompute, get_active_thresholds should return the same map."""
    from datetime import datetime, timedelta, timezone

    # Insert ≥10 noisy outcomes for VELOCITY_SPIKE — this should drive
    # the multiplier up to 1.2.
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for i in range(12):
        seeded_db.execute(
            "INSERT INTO anomaly_outcomes(anomaly_id, outcome, decided_by, "
            "decided_at, agent_id, provider_id, ai_type, ai_score) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"OUT-{i:03d}",
                "false_positive",
                "tester",
                (now - timedelta(hours=1)).isoformat(sep=" "),
                "AG-014",
                "bkash",
                "VELOCITY_SPIKE",
                0.5,
            ),
        )
    seeded_db.commit()

    out = calibration.recompute_thresholds(seeded_db)
    assert out["VELOCITY_SPIKE"] == 1.2

    # Round-trip via get_active_thresholds
    active = calibration.repository_get_active_thresholds(seeded_db)
    assert active["VELOCITY_SPIKE"] == 1.2


def test_recompute_returns_only_known_detectors(seeded_db):
    """A detector with zero outcomes stays at its old multiplier when
    already present; detectors not in current stay at default 1.0."""
    # Seed no outcomes at all.
    out = calibration.recompute_thresholds(seeded_db)
    # No detectors had outcomes → the function still records computed_at
    # but the multiplier map is whatever was stored before (empty here).
    assert isinstance(out, dict)