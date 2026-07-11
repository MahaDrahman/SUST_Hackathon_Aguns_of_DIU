# Chunk 01 — Project Skeleton

**Phase:** 0 (Alignment)
**Depends on:** nothing
**Blocks:** every subsequent chunk — the folder layout, env file, pre-commit
hook, and forbidden-word gate are infrastructure that all later chunks need.

---

## Goal

Stand up the `ai-service/` package skeleton with:

1. The directory layout from `AI_SERVICE_PLAN_REFINED.md` §8.
2. `requirements.txt` pinned to the versions in §11.
3. A `Dockerfile` (Node.js owner will consume this in their compose file).
4. A `.gitignore` that does not accidentally hide generated test artifacts.
5. **A pre-commit hook** that greps for forbidden words (`fraud|guilty|attack|
   block|freeze`) and fails if found. This is the safety guarantee in §4.9.
6. A pytest configuration that runs `test_provider_boundary.py` as a hard
   CI gate from the start (even before there are any providers in the DB —
   the test passes trivially on an empty DB but the *gate* is wired in early
   so it can never be skipped later).
7. `README.md` stub pointing to the chunks index.

## What to create

```
ai-service/
├── app.py                       # placeholder; full entry in chunk 02
├── routers/                     # empty __init__.py
├── services/                    # empty __init__.py
├── models/                      # empty __init__.py
├── templates/                   # empty for now (chunk 12 fills this)
├── data_access/                 # empty __init__.py
├── calendars/                   # empty __init__.py
├── tests/                       # empty __init__.py + test_provider_boundary.py stub
├── metrics/                     # empty __init__.py
├── .gitignore
├── .pre-commit-config.yaml
├── Dockerfile
├── pytest.ini
├── requirements.txt
└── README.md
```

## File contents

### `requirements.txt`

Pin exact versions. No ML frameworks — chunk 04's forecaster is
closed-form statistics on stdlib + a few small helpers from the pinned
deps. Total install completes in well under a minute on a fresh
virtualenv.

```
fastapi>=0.110,<0.116
uvicorn[standard]>=0.27,<0.32
pydantic>=2.6,<3.0
python-dateutil>=2.8,<3.0
pytest>=8.0,<9.0
pytest-asyncio>=0.23,<1.0
httpx>=0.27,<0.29
pre-commit>=3.6,<5.0
```

Pinned to the Python 3.12 ecosystem; install completes in <60s on a
fresh virtualenv. We deliberately do not pull in numpy, pandas, or
any ML framework — chunk 04's forecaster is closed-form statistics on
top of stdlib only.

### `Dockerfile`

```dockerfile
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PYTHONUNBUFFERED=1
EXPOSE 8001

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8001"]
```

Pin to 3.12 — it is what the team standardizes on.

### `pytest.ini`

```ini
[pytest]
asyncio_mode = auto
testpaths = tests
python_files = test_*.py
addopts = -v --tb=short
```

### `.gitignore`

Standard Python + editor + generated artifacts. Be explicit about not hiding
test scenario fixtures (they are checked in).

```
__pycache__/
*.py[cod]
*$py.class
*.so
.Python
.venv/
venv/
.env
.env.local
.pytest_cache/
.coverage
htmlcov/
.mypy_cache/
.ruff_cache/
.DS_Store
*.swp
*~
# But DO check in fixtures, validation artifacts, and the real MFS data
!tests/fixtures/
!VALIDATION.md
!../data/fidfs_time_series_data-MFS Transactions.csv
```

### `.pre-commit-config.yaml`

Two hooks: the forbidden-word grep, plus standard formatting/import-order
checks. The forbidden-word check is the one that actually enforces safety.

```yaml
repos:
  - repo: local
    hooks:
      - id: forbidden-words
        name: Forbidden safety words check
        description: Refuse to commit code that claims fraud or blocks accounts.
        entry: bash -c '! grep -rInE "fraud|guilty|attack|block|freeze" --include="*.py" --include="*.md" --include="*.json" -- app.py routers/ services/ models/ templates/ data_access/ calendars/ tests/ metrics/ || (echo "Forbidden safety word found. The AI service is advisory-only and never declares fraud or blocks." && exit 1)'
        language: system
        pass_filenames: false
        always_run: true

      - id: ruff
        name: ruff lint
        entry: ruff check --fix
        language: system
        types_or: [python]
        pass_filenames: false

      - id: ruff-format
        name: ruff format
        entry: ruff format
        language: system
        types_or: [python]
        pass_filenames: false
```

**Important:** the grep excludes `AI_SERVICE_PLAN_REFINED.md` and
`chunks/` — those documents legitimately discuss the *concept* of fraud to
explain what the service does NOT do. The hook only fires on actual code and
JSON template content.

### `tests/test_provider_boundary.py` (stub)

Empty-DB version that passes trivially. Chunk 03 extends it for real
queries. The point of including it in this chunk is to have the **file
present and passing** so chunks 04+ have a real CI gate to lean on.

```python
"""
Provider boundary test — placeholder.

Every DB query in data_access/repository.py MUST include provider_id in
WHERE. This test asserts that property on real queries once chunk 03 lands.
For now, with no repository functions yet, it just confirms the test runner
itself runs against the empty DB.
"""
import os


def test_provider_boundary_placeholder():
    # Real checks land in chunk 03. Until then, this passes trivially so
    # the CI pipeline can wire the gate in early.
    assert os.environ.get("AI_SERVICE_DB_PATH", ":memory:") is not None
```

### `README.md`

One screen. Real documentation goes in chunk 16.

```markdown
# AI Service — SUST CSE Carnival 2026

Python + FastAPI "math brain" for the multi-provider agent decision-support
prototype. Read-only analytics microservice consumed by the Node.js
backend.

## Quickstart (local)

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    uvicorn app:app --reload --port 8001

Then visit http://localhost:8001/docs.

## Layout

See `chunks/00_INDEX.md` for the implementation sequence.

## Status

In active development. See `VALIDATION.md` (chunk 14) once Phase 8 lands.
```

### `app.py` (placeholder)

Minimal FastAPI app that just serves `/health` so the Node.js side can verify
the service is alive. Chunk 02 replaces this with the full router mount.

```python
from fastapi import FastAPI

app = FastAPI(
    title="AI Service — Multi-Provider Agent Decision Support",
    version="0.1.0",
    description="Read-only analytics microservice. See /docs for the full contract.",
)


@app.get("/health")
def health():
    return {"status": "ok"}
```

## Verification

After implementing:

1. `pip install -r requirements.txt` succeeds in <60s.
2. `uvicorn app:app --port 8001` starts; `curl localhost:8001/health`
   returns `{"status":"ok"}`.
3. `pytest -v` runs and `test_provider_boundary_placeholder` passes.
4. `pre-commit install` then intentionally add a comment `# this is fraud`
   to any `.py` file; `git commit` should fail with the forbidden-word
   message. Revert before continuing.
5. `docker build .` succeeds. (Don't push yet — that is the Node.js owner's
   compose concern.)

## Gate (must all be green before chunk 02)

- [ ] `ai-service/` directory structure exists per the layout above.
- [ ] `pytest -v` passes (trivially — only the placeholder test exists).
- [ ] `pre-commit run --all-files` passes.
- [ ] Forbidden-word hook provably fails when triggered manually (then
  reverts cleanly).
- [ ] `uvicorn app:app` starts; `/health` returns 200.
- [ ] `docker build .` succeeds.

## Coordination notes

- The Node.js team is the eventual consumer of `GET /openapi.json`. Do
  **not** disable the OpenAPI schema endpoint in `app.py`; it is the source
  of their TS types (chunk 02 makes this explicit).
- The `simulation/` package is responsible for the `transactions.status`
  column. If it does not exist by the time chunk 08 starts, that becomes
  the highest-priority coordination ask, not a chunk-08 fix.