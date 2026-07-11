"""Prophet fit + artifact I/O.

Models stored at models_cache/<provider>/<agent_id>.json
Meta sidecar at models_cache/<provider>/<agent_id>.meta.json
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

PROPHET_PARAMS = dict(
    daily_seasonality=True,
    weekly_seasonality=True,
    yearly_seasonality=False,
    seasonality_mode="additive",
    changepoint_prior_scale=0.05,
    seasonality_prior_scale=10.0,
    interval_width=0.80,
    uncertainty_samples=1000,
    mcmc_samples=0,
)

try:
    from prophet import Prophet

    _HAS_PROPHET = True
except Exception:
    Prophet = None
    _HAS_PROPHET = False


@dataclass(frozen=True)
class FitResult:
    model_path: Path
    meta_path: Path
    fit_timestamp: datetime
    n_points: int
    changepoints: list[str]
    horizon_minutes: int


class SparseHistoryError(ValueError):
    """Not enough data to fit Prophet."""


class ModelNotFoundError(KeyError):
    """No cached model found."""


def _key_path(cache_dir: Path, agent_id: str, provider_id: str) -> Path:
    safe_agent = agent_id.replace("/", "_")
    safe_provider = provider_id.replace("/", "_")
    return cache_dir / safe_provider / f"{safe_agent}.json"


def fit_or_load(
    *,
    agent_id: str,
    provider_id: str,
    history: pd.DataFrame,
    cache_dir: Path,
    horizon_hours: int = 6,
) -> FitResult:
    """Fit or load a Prophet model for (agent, provider).

    history must have columns ['ds', 'y'] with >= 24 rows.
    Raises SparseHistoryError if history is too short.
    """
    if not _HAS_PROPHET:
        raise RuntimeError("Prophet not installed — pip install prophet")

    if history.empty or len(history) < 24:
        raise SparseHistoryError(
            f"Need >= 24 hourly points to fit Prophet; got {len(history)}."
        )

    key = _key_path(cache_dir, agent_id, provider_id)
    meta_path = key.with_suffix(".meta.json")

    # Return cached if fresh enough
    if key.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        last_ts = pd.Timestamp(meta["history_max_ts"])
        if history["ds"].max() <= last_ts:
            return FitResult(
                model_path=key,
                meta_path=meta_path,
                fit_timestamp=datetime.fromisoformat(meta["fit_timestamp"]),
                n_points=meta["n_points"],
                changepoints=meta["changepoints"],
                horizon_minutes=meta["horizon_minutes"],
            )

    # Fit fresh
    model = Prophet(**PROPHET_PARAMS)
    model.fit(history)

    key.parent.mkdir(parents=True, exist_ok=True)
    from prophet.serialize import model_to_json as _model_to_json

    key.write_text(_model_to_json(model), encoding="utf-8")

    changepoints = [pd.Timestamp(cp).isoformat() for cp in model.changepoints]
    meta = {
        "agent_id": agent_id,
        "provider_id": provider_id,
        "fit_timestamp": datetime.now(timezone.utc).isoformat(),
        "n_points": int(len(history)),
        "history_max_ts": history["ds"].max().isoformat(),
        "changepoints": changepoints,
        "horizon_minutes": horizon_hours * 60,
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    logger.info(
        "prophet_fit agent=%s provider=%s n_points=%d changepoints=%d",
        agent_id,
        provider_id,
        len(history),
        len(changepoints),
    )

    return FitResult(
        model_path=key,
        meta_path=meta_path,
        fit_timestamp=datetime.now(timezone.utc),
        n_points=int(len(history)),
        changepoints=changepoints,
        horizon_minutes=horizon_hours * 60,
    )


def load_cached(agent_id: str, provider_id: str, cache_dir: Path) -> FitResult:
    """Load a cached model without fitting. Raises ModelNotFoundError."""
    key = _key_path(cache_dir, agent_id, provider_id)
    meta_path = key.with_suffix(".meta.json")
    if not key.exists() or not meta_path.exists():
        raise ModelNotFoundError(f"No cached model for {agent_id}/{provider_id}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    return FitResult(
        model_path=key,
        meta_path=meta_path,
        fit_timestamp=datetime.fromisoformat(meta["fit_timestamp"]),
        n_points=meta["n_points"],
        changepoints=meta["changepoints"],
        horizon_minutes=meta["horizon_minutes"],
    )


def predict_future(
    fit: FitResult,
    *,
    periods_hours: int = 6,
    freq: str = "h",
) -> pd.DataFrame:
    """Run Prophet predict on a future dataframe.

    Returns DataFrame with ['ds', 'yhat', 'yhat_lower', 'yhat_upper'].
    Note: yhat_lower/yhat_upper are 80% PI (p10/p90) per PROPHET_PARAMS.
    """
    if not _HAS_PROPHET:
        raise RuntimeError("Prophet not installed")
    try:
        from prophet.serialize import model_from_json

        with open(fit.model_path, "r", encoding="utf-8") as f:
            model = model_from_json(f.read())
    except Exception:
        raise RuntimeError(f"Could not load model from {fit.model_path}")

    future = model.make_future_dataframe(periods=periods_hours, freq=freq)
    forecast = model.predict(future)
    return forecast[["ds", "yhat", "yhat_lower", "yhat_upper"]].tail(periods_hours)


def compute_in_sample_residuals(
    fit: FitResult,
    history: pd.DataFrame,
) -> pd.Series:
    """Compute in-sample residuals (y - yhat) for EWMA correction.

    Returns a Series indexed like history, with residual values.
    """
    if not _HAS_PROPHET:
        raise RuntimeError("Prophet not installed")
    try:
        from prophet.serialize import model_from_json

        with open(fit.model_path, "r", encoding="utf-8") as f:
            model = model_from_json(f.read())
    except Exception:
        raise RuntimeError(f"Could not load model from {fit.model_path}")

    in_sample = model.predict(history[["ds"]])
    residuals = history["y"].values - in_sample["yhat"].values
    return pd.Series(residuals, index=history.index)
