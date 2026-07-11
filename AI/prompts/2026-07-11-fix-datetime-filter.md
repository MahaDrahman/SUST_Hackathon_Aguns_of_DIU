# Commit prompt: fix datetime filter and connection generator bug

## What changed
- Removed `datetime('now', ?)` filter from `load_daily_drain_history` and `load_hourly_drain_history` — this used DB wall-clock time which is 2026, but synthetic data is in 2025, so the 365-day lookback missed all data. Now uses `LIMIT ?` instead.
- Removed unused `overload` import from `connection.py`.

## Why
When `seed_data.py` seeds data for 2025 but the DB's `datetime('now')` is 2026, the filter `ts >= datetime('now', '-365 days')` would only match data from Jul 2025 onward, missing the first 6 months of seeded data entirely.
