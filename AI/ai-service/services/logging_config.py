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
from datetime import datetime, timezone
from typing import Any, Dict


# Keys we never want to copy from the LogRecord __dict__ into the JSON
# payload — they're either redundant with the structured fields we always
# emit (name, levelname, …) or carry objects that don't survive json.dumps.
_RESERVED = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "message",
        "taskName",
    }
)


class JsonFormatter(logging.Formatter):
    """Emit each log record as a single JSON line on stdout."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        # Custom extras attached via logger.info(..., extra={"x": 1})
        for k, v in record.__dict__.items():
            if k in _RESERVED or k.startswith("_"):
                continue
            payload[k] = v
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    """Reset the root logger to emit JSON.

    Safe to call multiple times — useful in tests that reconfigure.
    """
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    root.addHandler(handler)
    root.setLevel(level)
