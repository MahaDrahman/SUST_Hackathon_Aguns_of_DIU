"""Seasonal-naive baseline (24h lag) for cold-start and ablation."""

from __future__ import annotations

import numpy as np
import pandas as pd


def naive_predict(
    history: pd.DataFrame,
    *,
    periods_hours: int = 6,
    seasonality_hours: int = 24,
) -> pd.DataFrame:
    """Predict next periods_hours using seasonality_hours lag.

    history must have columns ['ds', 'y'] (datetime, float).
    Returns DataFrame with ['ds', 'yhat', 'yhat_lower', 'yhat_upper'].
    Bands are +/-1.28 sigma of in-sample residuals (80% coverage).
    """
    if history.empty:
        last_y = 0.0
        last_ds = pd.Timestamp.now("UTC").floor("h")
        residuals_std = 0.0
    else:
        last_y = float(history["y"].iloc[-1])
        last_ds = history["ds"].iloc[-1]
        shifted = history["y"].shift(seasonality_hours)
        residuals = (history["y"] - shifted).dropna()
        residuals_std = float(residuals.std(ddof=1)) if len(residuals) > 1 else 0.0

    future_ds = pd.date_range(
        start=last_ds + pd.Timedelta(hours=1),
        periods=periods_hours,
        freq="h",
    )
    yhat = np.full(periods_hours, last_y)
    band = 1.28 * residuals_std
    return pd.DataFrame(
        {
            "ds": future_ds,
            "yhat": yhat,
            "yhat_lower": yhat - band,
            "yhat_upper": yhat + band,
        }
    )


def naive_forecast_minutes_remaining(
    *,
    current_balance_bdt: float,
    history: pd.DataFrame,
    safety_threshold_bdt: float = 5_000.0,
) -> float | None:
    """Minutes until balance hits threshold under naive prediction.
    Returns None if burn rate is effectively zero."""
    if history.empty:
        return None
    last_y = float(history["y"].iloc[-1])
    burn_per_min = max(0.0, last_y / 60.0)
    if burn_per_min < 1e-6:
        return None
    return (current_balance_bdt - safety_threshold_bdt) / burn_per_min
