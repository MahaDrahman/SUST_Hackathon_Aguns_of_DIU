"""Confidence derivation + isotonic calibration for Prophet PIs."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np

try:
    from sklearn.isotonic import IsotonicRegression

    _HAS_SK = True
except Exception:
    IsotonicRegression = None
    _HAS_SK = False

logger = logging.getLogger(__name__)

CALIBRATION_DIR = (
    Path(__file__).resolve().parent.parent / "models_cache" / "calibration"
)


@dataclass(frozen=True)
class ConfidenceLabel:
    label: str  # "LOW" | "MEDIUM" | "HIGH"
    value: float  # 0.0 .. 1.0
    pi_width_ratio: float  # (p90 - p10) / (2 * p50)


def _band_width_ratio(p10: float, p50: float, p90: float) -> float:
    if abs(p50) < 1e-6:
        return float("inf")
    return (p90 - p10) / (2.0 * abs(p50))


def label_from_band(p10: float, p50: float, p90: float) -> ConfidenceLabel:
    ratio = _band_width_ratio(p10, p50, p90)
    if ratio < 0.20:
        label, value = "HIGH", 0.90
    elif ratio < 0.40:
        label, value = "MEDIUM", 0.65
    elif ratio < 0.80:
        label, value = "LOW", 0.35
    else:
        label, value = "LOW", 0.20
    return ConfidenceLabel(label=label, value=value, pi_width_ratio=ratio)


def _calibration_path(provider_id: str) -> Path:
    safe = provider_id.replace("/", "_")
    return CALIBRATION_DIR / f"{safe}.csv"


def load_calibrator(provider_id: str):
    if not _HAS_SK:
        return None
    p = _calibration_path(provider_id)
    if not p.exists():
        return None
    pts = np.loadtxt(p, delimiter=",")
    if pts.size == 0:
        return None
    ir = IsotonicRegression(out_of_bounds="clip")
    ir.fit(pts[:, 0], pts[:, 1])
    return ir


def save_calibrator(
    provider_id: str, claimed: Iterable[float], actual: Iterable[float]
) -> None:
    claimed = np.asarray(list(claimed), dtype=float)
    actual = np.asarray(list(actual), dtype=float)
    if claimed.size != actual.size or claimed.size == 0:
        return
    CALIBRATION_DIR.mkdir(parents=True, exist_ok=True)
    pts = np.column_stack([claimed, actual])
    np.savetxt(_calibration_path(provider_id), pts, delimiter=",")


def apply_calibration(
    p10: float, p50: float, p90: float, calibrator
) -> tuple[float, float, float]:
    if calibrator is None:
        return p10, p50, p90
    gap = float(calibrator.predict([0.80])[0]) - 0.80
    center = p50
    half = (p90 - p10) / 2.0
    new_half = max(0.0, half * (1.0 + gap))
    return center - new_half, center, center + new_half
