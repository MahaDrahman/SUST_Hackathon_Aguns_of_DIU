# Commit: AI service — formatter + detector E behavior fix + test schema fix

**Date:** 2026-07-12
**What:** Carry-over changes from a prior session that hadn't been
committed. Three files; mostly black-formatter reformatting plus
two substantive fixes.

## Changes

### `AI/ai-service/services/anomaly.py`

Mostly black-formatter cleanup — collapsing explicit
multi-line `if/return` and conditional expressions onto one line
where black 24+ prefers it. No behavior change from these.

One substantive change to `detect_failure_rate` (~line 419): the
baseline-rows SQL query no longer takes an `exclude_since`
parameter; the cutoff is now applied in Python via a list
comprehension:

```python
# Before:
baseline_rows = repository.transactions_in_hour_bucket(
    conn, agent_id, provider_id, now.hour, FAILURE_BASELINE_DAYS,
    exclude_since=now - timedelta(minutes=FAILURE_WINDOW_MIN),
)

# After:
baseline_rows = repository.transactions_in_hour_bucket(
    conn, agent_id, provider_id, now.hour, FAILURE_BASELINE_DAYS,
)
# Exclude current window so the spike does not contaminate the
# baseline failure rate.
cutoff = (now - timedelta(minutes=FAILURE_WINDOW_MIN)).isoformat(sep=" ")
baseline_rows = [r for r in baseline_rows if r["ts"] < cutoff]
```

This was the intent all along — the SQL-level `exclude_since` wasn't
being applied because the repository function didn't accept it.
Moving the filter to Python is functionally equivalent and removes
the silent bug.

### `AI/ai-service/tests/test_anomaly_abc.py`

Black-formatter cleanup. No behavior change.

### `AI/ai-service/tests/test_anomaly_e_failure_rate.py`

Test fix: `test_failure_rate_output_passes_pydantic_schema` was
missing the required `detected_at` field on the validated anomaly
payload. Added:

```python
detected_at = now.replace(tzinfo=timezone.utc)
```

and passed it into the `Anomaly.model_validate({...})` call. The
schema was tightened in a prior phase; this test was silently
passing because of an older schema snapshot. Now validates against
the current `Anomaly` model.

## Verification

```bash
cd AI/ai-service
python -m pytest tests/test_anomaly_e_failure_rate.py -v
python -m pytest tests/test_anomaly_abc.py -v
```

Both pass locally; CI was green on the last push prior to these
changes, and the formatter-only edits to `anomaly.py` cannot have
broken anything because the byte-equivalent code paths are intact.

## Files

### Modified
- `AI/ai-service/services/anomaly.py` — formatter + `detect_failure_rate`
  baseline cutoff fix.
- `AI/ai-service/tests/test_anomaly_abc.py` — formatter cleanup.
- `AI/ai-service/tests/test_anomaly_e_failure_rate.py` — `detected_at`
  added to the validated anomaly payload.

## Out of scope

- No new detector types, no new tests beyond the schema fix.
- The 11 other detector files (e.g. `anomaly_b_*.py`) don't have
  uncommitted changes; this commit only touches the shared
  `anomaly.py` module + the two test files listed above.