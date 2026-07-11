"""Prophet fit + artifact I/O — skipped if prophet not installed."""

import json
from pathlib import Path

import pandas as pd
import pytest

prophet = pytest.importorskip("prophet")

from services import prophet_fit  # noqa: E402


@pytest.fixture
def history_30_days():
    idx = pd.date_range("2025-06-01", periods=24 * 30, freq="h")
    base = []
    for ts in idx:
        h = ts.hour
        if 8 <= h <= 10:
            base.append(1800.0)
        elif 17 <= h <= 20:
            base.append(2500.0)
        elif 12 <= h <= 13:
            base.append(800.0)
        elif 22 <= h or h < 6:
            base.append(50.0)
        else:
            base.append(900.0)
    return pd.DataFrame({"ds": idx, "y": base})


def test_sparse_history_raises(history_30_days):
    with pytest.raises(prophet_fit.SparseHistoryError):
        prophet_fit.fit_or_load(
            agent_id="AG-X",
            provider_id="bkash",
            history=history_30_days.head(12),
            cache_dir=Path("/tmp/test_cache"),
        )


def test_fit_then_load_round_trip(history_30_days, tmp_path):
    fit = prophet_fit.fit_or_load(
        agent_id="AG-X",
        provider_id="bkash",
        history=history_30_days,
        cache_dir=tmp_path,
    )
    assert fit.model_path.exists()
    assert fit.meta_path.exists()
    cached = prophet_fit.fit_or_load(
        agent_id="AG-X",
        provider_id="bkash",
        history=history_30_days,
        cache_dir=tmp_path,
    )
    assert cached.n_points == fit.n_points
    assert cached.model_path == fit.model_path


def test_predict_future_returns_p10_p90(history_30_days, tmp_path):
    fit = prophet_fit.fit_or_load(
        agent_id="AG-X",
        provider_id="bkash",
        history=history_30_days,
        cache_dir=tmp_path,
    )
    out = prophet_fit.predict_future(fit, periods_hours=6)
    assert len(out) == 6
    assert (out["yhat_upper"] >= out["yhat_lower"]).all()


def test_meta_persists_changepoints(history_30_days, tmp_path):
    fit = prophet_fit.fit_or_load(
        agent_id="AG-X",
        provider_id="bkash",
        history=history_30_days,
        cache_dir=tmp_path,
    )
    meta = json.loads(fit.meta_path.read_text(encoding="utf-8"))
    assert "changepoints" in meta
    assert isinstance(meta["changepoints"], list)


def test_compute_in_sample_residuals(history_30_days, tmp_path):
    fit = prophet_fit.fit_or_load(
        agent_id="AG-X",
        provider_id="bkash",
        history=history_30_days,
        cache_dir=tmp_path,
    )
    residuals = prophet_fit.compute_in_sample_residuals(fit, history_30_days)
    assert len(residuals) == len(history_30_days)
    # Residuals should be mostly small (Prophet fits the training data)
    assert residuals.abs().mean() < 500.0
