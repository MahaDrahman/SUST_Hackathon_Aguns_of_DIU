"""Per-(agent, provider) adaptive thresholds — refined plan §4.6."""

from __future__ import annotations

from typing import List

import numpy as np


def adaptive_threshold(
    history: List[float],
    default: float,
    history_min_n: int = 30,
    percentile: float = 99,
) -> float:
    """redacted"""
    if len(history) < history_min_n:
        return default
    return max(float(np.percentile(history, percentile)), default)


def adaptive_count_threshold(
    history: List[int],
    default: int,
    history_min_n: int = 30,
    percentile: float = 99,
) -> int:
    """Integer variant for count-based detectors (e.g. Detector B
    MIN_COUNT)."""
    return int(
        np.ceil(
            adaptive_threshold(
                [float(x) for x in history],
                default,
                history_min_n,
                percentile,
            )
        )
    )
