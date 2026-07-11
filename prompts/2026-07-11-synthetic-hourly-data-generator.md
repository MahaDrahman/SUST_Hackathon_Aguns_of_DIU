# Synthetic Hourly Data Generator

## Prompt

> Implement @chunks/03b_synthetic_hourly_data_generator.md . This is part of a multi file instruction of the prophet training pipeline and infrence. So get ready for more incoming ones in later messages

## Chunk Spec

Reference: `chunks/03b_synthetic_hourly_data_generator.md`

### Goal

Build a synthetic-hourly data generator that:
1. Reads the real Bangladesh Bank monthly MFS dataset
2. Derives per-month, per-category priors from real data
3. Defines a 24-hour Bangladesh daily profile with category-specific hour weights
4. For each (agent_id, provider_id), generates hourly transactions over a target month range
5. Writes rows into transactions, balances, and provider_feeds tables

### Files Created

- `ai-service/data_access/mfs_real_loader.py` — loads real monthly CSV
- `ai-service/data_access/mfs_daily_profile.py` — 24-hour + per-category hour weights
- `ai-service/data_access/synthetic_hourly.py` — the generator
- `ai-service/scripts/seed_synthetic_data.py` — CLI entry point
- `ai-service/tests/test_mfs_real_loader.py`
- `ai-service/tests/test_mfs_daily_profile.py`
- `ai-service/tests/test_synthetic_hourly.py`

### Verification

- `pytest tests/test_mfs_real_loader.py -v` — green
- `pytest tests/test_mfs_daily_profile.py -v` — green
- `pytest tests/test_synthetic_hourly.py -v` — green
- `pre-commit run --all-files` — passes
