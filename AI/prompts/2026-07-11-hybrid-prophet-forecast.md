# Prompt: Hybrid Prophet Forecast Implementation

**User request (2026-07-11):** Implement the hybrid forecast approach combining Prophet seasonal baseline with EWMA residual correction and a naive fallback for cold starts. This is part of the Prophet training pipeline and inference system.

## Key decisions

- **12 months of synthetic data** (Jan'25 – Jul'25, extended from original 7)
- **Additive seasonality** (not multiplicative) — handles zeros in overnight hours
- **Hybrid formula:** `forecast = Prophet_baseline + EWMA_residual_correction`
- **Cold start:** Naive (last-observed-value) predictor until >= 24 hourly data points
- **Confidence:** PI-width ratio → LOW/MEDIUM/HIGH label
- **Regime:** CV < 0.25 → NORMAL, else VOLATILE
- **DB stays** as integration layer; Prophet trains from aggregated hourly data

## Files created/modified

| File | Action |
|------|--------|
| `services/prophet_fit.py` | NEW — Prophet fit/predict/serialize/deserialize, cache I/O |
| `services/forecaster_state.py` | NEW — In-process cache + background fit scheduler |
| `services/naive_baseline.py` | NEW — Naive last-value predictor + ETA calculation |
| `services/confidence.py` | NEW — PI-width → label + optional isotonic calibration |
| `services/forecaster.py` | NEW — Orchestrates warm/cold paths, returns ForecastResponse |
| `data_access/repository.py` | MODIFIED — Added `load_hourly_drain_history()` |
| `train_prophet.py` | MODIFIED — 12 months, additive seasonality, timezone fix |
| `tests/test_prophet_fit.py` | NEW — 5 tests |
| `tests/test_forecaster.py` | NEW — 4 tests |
| `tests/test_confidence.py` | NEW — 5 tests (1 skipped: sklearn) |
| `tests/test_naive_baseline.py` | NEW — 5 tests |
