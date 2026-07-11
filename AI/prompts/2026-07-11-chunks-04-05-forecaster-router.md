# Chunk 04-05 — Forecaster Service + Forecast Router

## What was done

### Chunk 04: Forecaster Service (`services/forecaster.py`)
Full stateful EWMA + seasonal-naive blend forecaster per spec:
- `update_ewma()` — time-aware alpha EWMA with in-memory state
- `compute_seasonal_rate()` — hour×day-type buckets from transaction history
- `compute_regime()` — short/long volatility windows
- `compute_quantile_bands()` — p10/p50/p90 from rate history
- `compute_confidence()` — band-derived with tx_count floors and feed-status downgrade
- `project_eta()` — main entry point returning full forecast dict
- `project_eta_naive_tumbling()` — ablation baseline (2-hour window)
- `project_eta_ewma_only()` — ablation variant (no seasonal blend)
- Module-level state dicts with `reset_state()` for tests

Tests:
- `test_forecaster.py` — 9 unit tests (burn rate, gap handling, negative balance, regime, seasonal weight)
- `test_forecaster_calibration.py` — calibration smoke test (80% coverage at p10/p90)
- `test_forecaster_ablation.py` — full model vs naive ablation check

### Chunk 05: Forecast Router (`routers/forecast.py`)
HTTP layer per spec §9.2:
- `GET /forecast/{agent_id}` — all four scopes + aggregate warning
- `GET /forecast/{agent_id}/{provider_id}` — single scope with validation
- `POST /forecast/ingest` — push single tx through EWMA state
- What-if: `?demand_mult=2.5` (uniform) and `?demand_mult_provider=bkash:2.5` (per-provider)
- Feed-status downgrade layer (no-op until chunk 11)

Updated `app.py` — removed placeholder, mounted router.

Tests:
- `test_forecast_router.py` — 5 end-to-end tests via TestClient with shared in-memory DB

### Cleanup
- Removed orphaned `services/naive_baseline.py` and `tests/test_naive_baseline.py`

## Verification
- 75 passed, 1 skipped (skipped = sklearn not installed)
- ruff lint + format clean
