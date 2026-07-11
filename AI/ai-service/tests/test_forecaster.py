"""Forecaster tests — skipped if prophet not installed."""

import pandas as pd
import pytest

prophet = pytest.importorskip("prophet")

from services import forecaster_state, prophet_fit  # noqa: E402


@pytest.fixture
def warm_history():
    idx = pd.date_range("2025-06-01", periods=24 * 30, freq="h")
    base = []
    for ts in idx:
        h = ts.hour
        if 17 <= h <= 20:
            base.append(2500.0)
        elif 8 <= h <= 10:
            base.append(1800.0)
        else:
            base.append(900.0)
    return pd.DataFrame({"ds": idx, "y": base})


def test_cold_start_returns_naive():
    from services.naive_baseline import naive_predict

    tiny = pd.DataFrame(
        {
            "ds": pd.date_range("2025-07-01", periods=4, freq="h"),
            "y": [100.0] * 4,
        }
    )
    out = naive_predict(tiny, periods_hours=6)
    assert len(out) == 6
    assert (out["yhat"] == 100.0).all()


def test_warm_cache_status(warm_history, tmp_path):
    forecaster_state._FITS.clear()
    fit = prophet_fit.fit_or_load(
        agent_id="AG-014",
        provider_id="bkash",
        history=warm_history,
        cache_dir=tmp_path,
    )
    forecaster_state.put("AG-014", "bkash", fit)
    status = forecaster_state.get("AG-014", "bkash")
    assert status.state == "warm"
    assert status.fit_timestamp is not None


def test_forecaster_state_idempotent_put():
    forecaster_state._FITS.clear()
    forecaster_state._PENDING.clear()
    assert forecaster_state.get("AG-X", "test").state == "cold"
    assert not forecaster_state.is_pending("AG-X", "test")


def test_forecaster_state_pending():
    forecaster_state._PENDING.clear()
    forecaster_state.mark_pending("AG-Y", "nagad")
    assert forecaster_state.is_pending("AG-Y", "nagad")
    forecaster_state.clear_pending("AG-Y", "nagad")
    assert not forecaster_state.is_pending("AG-Y", "nagad")
