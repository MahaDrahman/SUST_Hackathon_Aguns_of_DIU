# Commit: Pure EWMA Forecast Pipeline

**Date:** 2026-07-11
**What:** Replace Prophet training pipeline with pure EWMA + profile expansion.

## Summary

Dropped Prophet entirely. The forecast pipeline now uses EWMA on daily data
and expands predictions to hourly using Bangladesh MFS 24-hour profiles.

## Files Changed

### New
- `data_access/synthetic_daily.py` — Fast daily data generator (30 rows/agent/month vs 720)
- `data_access/mfs_daily_profile.py` — 24-hour category weight profiles
- `data_access/mfs_real_loader.py` — Real CSV loader for monthly priors
- `seed_data.py` — CLI to seed 12 months of synthetic daily data
- `services/forecaster.py` — Pure EWMA forecaster (no Prophet)
- `services/naive_baseline.py` — EWMA predictor + profile expansion
- `services/confidence.py` — Band-width → confidence label mapping

### Deleted
- `services/prophet_fit.py` — No longer needed
- `services/forecaster_state.py` — No longer needed
- `train_prophet.py` — Replaced by `seed_data.py`
- `scripts/seed_synthetic_data.py` — Replaced by `seed_data.py`

### Updated
- `tests/test_forecaster.py` — Pure EWMA tests
- `tests/test_naive_baseline.py` — EWMA baseline tests
- `tests/test_synthetic_hourly.py` — Tests daily generator
- `tests/conftest.py` — Added `seeded_daily_db` fixture

## Architecture

```
Seed: daily rows → SQLite (fast)
EWMA: predicts daily totals from recent history
Profile: expands daily → 24 hourly buckets
Output: ForecastResponse with hourly burn rate, confidence, regime, ETA
```
