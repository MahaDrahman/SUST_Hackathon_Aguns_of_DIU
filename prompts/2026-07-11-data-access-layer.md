# AI Service Data Access Layer

## Prompt

> ok. If that's the case start implementing @chunks/03_data_access_layer.md the data access layer of the AI. And add it to the prompts

## Chunk Spec

Reference: `chunks/03_data_access_layer.md`

### Goal

Implement the read-only DB access layer:

1. **Single chokepoint** — every read goes through functions in `data_access/repository.py`.
2. **Provider isolation at the code level** — every function takes a `provider_id` and includes it in `WHERE`.
3. **Provider isolation at the DB level** — the connection uses a separate DB user with `SELECT` permission only.
4. **Bangladesh holiday calendar** — `calendars/bd_holidays.py` returns whether a date is a pre-holiday eve.
5. **A real `test_provider_boundary.py`** — replaces the placeholder from chunk 01; now the CI gate.

### Files Created

- `ai-service/data_access/__init__.py`
- `ai-service/data_access/connection.py` — DB session lifecycle
- `ai-service/data_access/repository.py` — all read-only query functions
- `ai-service/calendars/__init__.py`
- `ai-service/calendars/bd_holidays.py` — Bangladesh holiday calendar
- `ai-service/tests/conftest.py` — shared fixture: in-memory DB + schema
- `ai-service/tests/test_provider_boundary.py` — real provider boundary tests

### Verification

- `pytest tests/test_provider_boundary.py -v` — green
- `pytest -v` (whole suite) — green
- `pre-commit run --all-files` — passes
- `bd_holidays.is_pre_holiday(date(2026, 3, 19))` → True
