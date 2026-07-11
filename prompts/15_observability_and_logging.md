# Chunk 15 — Observability and Logging

**Phase:** 7 (Integration + polish)
**Depends on:** chunks 05 (forecast router), 10 (anomaly router), 11
(data quality router), 12 (narrate), 13 (metrics)
**Blocks:** chunk 17 (integration smoke tests look at request IDs in logs)

---

## Goal

Make the service **operable**, not just functionally complete:

1. **Structured JSON logs** — one event per request, one per state update,
   with a `request_id` so a demo-day incident can be traced end-to-end.
2. **`/health` endpoint** — already stubbed in chunk 01; harden it now
   that everything is wired.
3. **`/metrics/internal`** (separate from `/metrics/*` evaluation
   endpoints) — counters for production observability: request_count by
   endpoint, request_errors, EWMA-update latency, ablation results
   emitted.

This chunk is **not** about adding a new endpoint surface area — it's
about consistent request lifecycle instrumentation across every endpoint
that already exists.

## What to create

```
services/
├── logging_config.py      ← JSON logger setup
├── middleware.py          ← request_id + structured log middleware
└── (no other changes — middleware plugs into app.py)
└── tests/
    └── test_observability.py
```

## File: `services/logging_config.py`

```python
"""Structured JSON logging.

Why JSON: demos export logs to stdout where judges / grep can't easily
parse them; if the team needs to debug a live request, JSON logs are
trivially `jq`-able.

Always log:
- request_id (UUID)
- method + path
- status_code
- duration_ms
- Anomaly count returned (for /anomalies)
- ETA returned (for /forecast)
"""
from __future__ import annotations

import json
import logging
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        # Custom extras attached via logger.info(..., extra={"x": 1})
        for k, v in record.__dict__.items():
            if k in (
                "name", "msg", "args", "levelname", "levelno", "pathname",
                "filename", "module", "exc_info", "exc_text", "stack_info",
                "lineno", "funcName", "created", "msecs", "relativeCreated",
                "thread", "threadName", "processName", "process",
                "message", "taskName",
            ):
                continue
            payload[k] = v
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
```

## File: `services/middleware.py`

```python
"""FastAPI middleware — request_id and request-scoped logging.

One middleware is registered globally; every request gets:
  - a request_id (UUID4, surfaced as X-Request-ID response header)
  - a single access-log entry with duration_ms
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Callable

from fastapi import Request, Response


logger = logging.getLogger("ai-service.access")


async def request_id_middleware(request: Request, call_next: Callable):
    request_id = request.headers.get("x-request-id", str(uuid.uuid4()))
    request.state.request_id = request_id

    t0 = time.perf_counter()
    response: Response = await call_next(request)
    duration_ms = (time.perf_counter() - t0) * 1000.0

    logger.info(
        "request_completed",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": round(duration_ms, 1),
        },
    )
    response.headers["X-Request-ID"] = request_id
    return response
```

## Update `app.py`

Plug the middleware and the logging config in:

```python
import logging
from fastapi import FastAPI

from services.logging_config import configure_logging
from services.middleware import request_id_middleware


configure_logging()
logger = logging.getLogger("ai-service")


app = FastAPI(
    title="AI Service — Multi-Provider Agent Decision Support",
    version="1.0.0",
    description=...,
)

app.middleware("http")(request_id_middleware)


# Existing mounts from earlier chunks...
# from routers import forecast, anomalies, data_quality, narrate
# from metrics.routers import metrics
# ...
```

Plus harden `/health` to actually check the DB:

```python
import sqlite3

from data_access.connection import get_db_path


@app.get("/health", response_model=HealthResponse, tags=["meta"])
def health():
    db_ok = False
    try:
        conn = sqlite3.connect(get_db_path())
        conn.execute("SELECT 1").fetchone()
        conn.close()
        db_ok = True
    except sqlite3.Error:
        pass
    return HealthResponse(
        status="ok",
        version="1.0.0",
        db_reachable=db_ok,
        known_providers=[ProviderEnum.BKASH, ProviderEnum.NAGAD,
                          ProviderEnum.ROCKET, ProviderEnum.CASH],
    )
```

## File: `tests/test_observability.py`

```python
"""Tests for request_id propagation, health, and JSON logs."""
import json

from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def test_health_includes_db_status():
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert "db_reachable" in data
    assert isinstance(data["known_providers"], list)
    assert len(data["known_providers"]) == 4


def test_response_carries_request_id_header():
    r = client.get("/health")
    assert "x-request-id" in {k.lower() for k in r.headers.keys()}
    rid = r.headers.get("x-request-id")
    assert rid and len(rid) >= 8    # UUID-shaped


def test_supplied_request_id_is_echoed_back():
    r = client.get("/health", headers={"x-request-id": "test-rid-001"})
    assert r.headers.get("x-request-id") == "test-rid-001"


def test_request_appears_in_access_log(caplog):
    import logging
    caplog.set_level(logging.INFO)
    r = client.get("/health")
    assert r.status_code == 200
    found = any("request_completed" in rec.message for rec in caplog.records)
    assert found, "Expected request_completed access-log entry"


def test_db_health_returns_false_when_db_path_invalid():
    """If the DB path is broken, /health surfaces it."""
    import os
    os.environ["AI_SERVICE_DB_PATH"] = "/nonexistent/path/to/db.sqlite"
    try:
        r = client.get("/health")
        data = r.json()
        # /health still returns 200, but db_reachable=False
        assert data["db_reachable"] is False
    finally:
        os.environ.pop("AI_SERVICE_DB_PATH", None)
```

## Verification

1. `pytest tests/test_observability.py -v` all green.
2. `uvicorn app:app --reload --port 8001` →
   `curl -H 'X-Request-ID: my-trace-001' localhost:8001/health -i` —
   response carries `X-Request-ID: my-trace-001` and the server log shows
   one JSON line with `"request_id": "my-trace-001"`.
3. `pytest -v` (entire suite) green — no regression.
4. `pre-commit run --all-files` passes.

## Gate (must all be green before chunk 16)

- [ ] All five tests above pass.
- [ ] `/health` returns `db_reachable` correctly.
- [ ] Each request gets a request_id (random or supplied).
- [ ] Request IDs appear in logs.
- [ ] Logs are JSON-formatted.

## Coordination notes

- **The Node.js side may want request-id propagation too.** If they
  propagate `X-Request-ID` from incoming HTTP requests, the
  `request_id_middleware` will pass it through — both sides get the
  same trace identifier. Mention this in the integration handoff.
- **Don't log request bodies.** PII risk (the synthetic data uses
  account hashes but not real PII). The access log only logs method,
  path, status, duration. Body logging is opt-in per route, never global.
- **`/metrics/internal` is intentionally omitted from this chunk.**
  Production-grade Prometheus exposition is a separate chunk's worth of
  work and isn't load-bearing for the demo. Add it only if the judges
  ask for it.
- **Don't break the existing chunk 02 `/health` schema.** The response
  shape is contracted — only the `db_reachable` field is added. Existing
  callers that ignored `db_reachable` continue working.