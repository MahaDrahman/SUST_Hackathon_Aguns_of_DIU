"""FastAPI middleware — request_id and request-scoped logging.

One middleware is registered globally; every request gets:
  - a request_id (UUID4, surfaced as X-Request-ID response header)
  - a single access-log entry with duration_ms

PII safety: never log request bodies. The access log only carries
method, path, status_code, duration_ms, and request_id.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Callable

from fastapi import Request, Response


logger = logging.getLogger("ai-service.access")


async def request_id_middleware(request: Request, call_next: Callable):
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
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
