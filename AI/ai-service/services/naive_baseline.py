"""EWMA-based daily predictor + hourly profile expansion.

This is the primary prediction engine. No training required — the
algorithm computes predictions on-the-fly from recent daily history.

Flow:
    1. Load daily drain totals from DB (via repository)
    2. EWMA predicts the next day's total drain
    3. Profile expansion distributes daily total → 24 hourly values
    4. Confidence bands from rolling residual std
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from data_access.mfs_daily_profile import hour_weights_for


# EWMA smoothing factor: higher = more reactive to recent data.
# 0.3 ≈ effective window of ~6.7 days (1/alpha ≈ 3.3 day half-life).
EWMA_ALPHA = 0.3

# Number of standard deviations for 80% prediction interval.
Z_80 = 1.28


def ewma_predict_daily(
    history: pd.DataFrame,
    *,
    periods_days: int = 1,
    alpha: float = EWMA_ALPHA,
) -> pd.DataFrame:
    """Predict next N days using EWMA on daily drain totals.

    ``history`` must have columns ``['ds', 'y']`` where *ds* is a
    datetime/date and *y* is the daily cash-out total.

    Returns DataFrame with columns
    ``['ds', 'yhat', 'yhat_lower', 'yhat_upper']``.
    Bands are ±1.28σ of EWMA in-sample residuals (≈80 % coverage).
    """
    if history.empty:
        return pd.DataFrame(
            {
                "ds": pd.date_range(
                    pd.Timestamp.now("UTC").normalize(),
                    periods=periods_days,
                    freq="D",
                ),
                "yhat": np.zeros(periods_days),
                "yhat_lower": np.zeros(periods_days),
                "yhat_upper": np.zeros(periods_days),
            }
        )

    series = history["y"].astype(float).values
    last_ds = pd.Timestamp(history["ds"].iloc[-1])

    # EWMA fitted values
    ewma_val = series[0]
    fitted = [ewma_val]
    for v in series[1:]:
        ewma_val = alpha * v + (1.0 - alpha) * ewma_val
        fitted.append(ewma_val)

    # In-sample residuals
    fitted_arr = np.array(fitted)
    residuals = series - fitted_arr
    if len(residuals) > 1:
        resid_std = float(np.std(residuals, ddof=1))
    else:
        resid_std = (
            float(np.abs(residuals[0])) if len(residuals) else series.mean() * 0.2
        )

    # Forecast: the last EWMA value is the prediction for all future days
    yhat_val = float(fitted_arr[-1])
    band = Z_80 * resid_std

    future_ds = pd.date_range(
        start=last_ds + pd.Timedelta(days=1), periods=periods_days, freq="D"
    )

    return pd.DataFrame(
        {
            "ds": future_ds,
            "yhat": np.full(periods_days, yhat_val),
            "yhat_lower": np.full(periods_days, max(0.0, yhat_val - band)),
            "yhat_upper": np.full(periods_days, yhat_val + band),
        }
    )


def expand_daily_to_hourly(
    daily_total: float,
    category: str = "cash_out",
) -> list[float]:
    """Distribute a daily total into 24 hourly values using the MFS profile.

    Returns a list of 24 floats that sum to ``daily_total``.
    """
    weights = hour_weights_for(category)
    return [daily_total * w for w in weights]


def ewma_forecast_minutes_remaining(
    *,
    current_balance_bdt: float,
    predicted_hourly_bdt: float,
    safety_threshold_bdt: float = 5_000.0,
) -> float | None:
    """Minutes until balance hits safety threshold.

    Uses the EWMA-predicted hourly rate (first hour) to estimate
    minutes remaining. Returns None if rate is effectively zero.
    """
    burn_per_min = max(0.0, predicted_hourly_bdt / 60.0)
    if burn_per_min < 1e-6:
        return None
    return max(0.0, (current_balance_bdt - safety_threshold_bdt) / burn_per_min)


def ewma_cv_from_residuals(history: pd.DataFrame, alpha: float = EWMA_ALPHA) -> float:
    """Coefficient of variation of EWMA in-sample residuals.

    Low CV → predictions are tight → high confidence.
    High CV → noisy history → low confidence.
    """
    if len(history) < 2:
        return 0.5  # moderate uncertainty for tiny histories

    series = history["y"].astype(float).values
    ewma_val = series[0]
    fitted = [ewma_val]
    for v in series[1:]:
        ewma_val = alpha * v + (1.0 - alpha) * ewma_val
        fitted.append(ewma_val)

    residuals = series - np.array(fitted)
    mean_abs = float(np.mean(np.abs(series)))
    if mean_abs < 1e-6:
        return 0.0
    return float(np.std(residuals, ddof=1)) / mean_abs
