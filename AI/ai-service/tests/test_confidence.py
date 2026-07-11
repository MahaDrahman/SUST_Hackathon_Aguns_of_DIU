"""Confidence derivation + isotonic calibration tests."""

import math

import pytest

from services.confidence import (
    _HAS_SK,
    label_from_band,
    apply_calibration,
    save_calibrator,
    load_calibrator,
)


def test_label_from_band_high_when_narrow():
    lab = label_from_band(95.0, 100.0, 105.0)
    assert lab.label == "HIGH"
    assert lab.value == 0.90


def test_label_from_band_medium():
    lab = label_from_band(80.0, 100.0, 120.0)
    assert lab.label in ("MEDIUM", "HIGH")


def test_label_from_band_low_when_wide():
    lab = label_from_band(50.0, 100.0, 150.0)
    assert lab.label == "LOW"


def test_label_from_band_returns_inf_cv_at_zero():
    lab = label_from_band(-1.0, 0.0, 1.0)
    assert math.isinf(lab.pi_width_ratio)


def test_apply_calibration_noop_without_calibrator():
    p10, p50, p90 = apply_calibration(80.0, 100.0, 120.0, None)
    assert (p10, p50, p90) == (80.0, 100.0, 120.0)


@pytest.mark.skipif(not _HAS_SK, reason="sklearn not installed")
def test_calibration_round_trip(tmp_path, monkeypatch):
    from services import confidence as conf_mod

    monkeypatch.setattr(conf_mod, "CALIBRATION_DIR", tmp_path)
    claimed = [0.50, 0.60, 0.70, 0.80, 0.90, 0.95]
    actual = [0.45, 0.58, 0.72, 0.75, 0.88, 0.94]
    save_calibrator("bkash", claimed, actual)
    ir = load_calibrator("bkash")
    assert ir is not None
    pred = ir.predict(claimed)
    for a, b in zip(pred, pred[1:]):
        assert b >= a - 1e-9
