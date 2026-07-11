"""Forecaster state — in-process cache + background fit scheduler."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import pandas as pd

from services import prophet_fit

logger = logging.getLogger(__name__)

_FITS: dict[tuple[str, str], prophet_fit.FitResult] = {}
_LOCK = threading.Lock()
_PENDING: set[tuple[str, str]] = set()
_PENDING_LOCK = threading.Lock()


@dataclass
class CacheStatus:
    state: str  # "warm" | "cold"
    fit_timestamp: datetime | None = None
    n_points: int | None = None


def get(agent_id: str, provider_id: str) -> CacheStatus:
    with _LOCK:
        fit = _FITS.get((agent_id, provider_id))
    if fit is None:
        return CacheStatus(state="cold")
    return CacheStatus(
        state="warm", fit_timestamp=fit.fit_timestamp, n_points=fit.n_points
    )


def put(agent_id: str, provider_id: str, fit: prophet_fit.FitResult) -> None:
    with _LOCK:
        _FITS[(agent_id, provider_id)] = fit


def is_pending(agent_id: str, provider_id: str) -> bool:
    with _PENDING_LOCK:
        return (agent_id, provider_id) in _PENDING


def mark_pending(agent_id: str, provider_id: str) -> None:
    with _PENDING_LOCK:
        _PENDING.add((agent_id, provider_id))


def clear_pending(agent_id: str, provider_id: str) -> None:
    with _PENDING_LOCK:
        _PENDING.discard((agent_id, provider_id))


def schedule_background_fit(
    *,
    agent_id: str,
    provider_id: str,
    history_loader: Callable[[str, str], pd.DataFrame],
    cache_dir: Path,
    on_complete: Callable[[str, str, prophet_fit.FitResult], None] | None = None,
) -> None:
    """Kick off a background Prophet fit. Idempotent."""
    if is_pending(agent_id, provider_id):
        return
    if get(agent_id, provider_id).state == "warm":
        return
    mark_pending(agent_id, provider_id)

    def _worker() -> None:
        t0 = time.perf_counter()
        try:
            history = history_loader(agent_id, provider_id)
            if len(history) < 24:
                logger.info(
                    "prophet_skip agent=%s provider=%s reason=sparse n=%d",
                    agent_id,
                    provider_id,
                    len(history),
                )
                return
            fit = prophet_fit.fit_or_load(
                agent_id=agent_id,
                provider_id=provider_id,
                history=history,
                cache_dir=cache_dir,
            )
            put(agent_id, provider_id, fit)
            logger.info(
                "prophet_fit_done agent=%s provider=%s n_points=%d elapsed=%.2fs",
                agent_id,
                provider_id,
                fit.n_points,
                time.perf_counter() - t0,
            )
            if on_complete is not None:
                on_complete(agent_id, provider_id, fit)
        except Exception as exc:
            logger.exception(
                "prophet_fit_failed agent=%s provider=%s err=%s",
                agent_id,
                provider_id,
                exc,
            )
        finally:
            clear_pending(agent_id, provider_id)

    threading.Thread(
        target=_worker,
        name=f"prophet-{agent_id}-{provider_id}",
        daemon=True,
    ).start()
