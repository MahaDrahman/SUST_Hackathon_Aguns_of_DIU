"""Bangladesh zone distance lookup for Pattern 6b (implausible travel).

Approximated distances (km) between representative zones. Used only by
Detector 6b — if `zone_id` is not in this table, the detector degrades
gracefully (no findings).

This is intentionally a flat module so the lookup is O(1) per check and
does not pull in geocoding services at runtime. Distances are symmetric.

Zones are coarse areas (division-level) — exact travel-time math is out
of scope for this detector. Speed threshold is 120 km/h.
"""

from __future__ import annotations

from typing import Dict, Tuple


# Symmetric: _KM[a][b] == _KM[b][a]
_KM: Dict[str, Dict[str, float]] = {
    "DHK-N": {
        "DHK-N": 0.0,
        "DHK-S": 15.0,
        "CTG-N": 264.0,
        "CTG-S": 264.0,
        "SYL": 241.0,
        "RAJ": 245.0,
        "KHL": 166.0,
        "BAR": 144.0,
    },
    "DHK-S": {
        "DHK-S": 0.0,
        "DHK-N": 15.0,
        "CTG-N": 264.0,
        "CTG-S": 264.0,
        "SYL": 241.0,
        "RAJ": 245.0,
        "KHL": 166.0,
        "BAR": 144.0,
    },
    "CTG-N": {
        "CTG-N": 0.0,
        "CTG-S": 25.0,
        "DHK-N": 264.0,
        "DHK-S": 264.0,
        "SYL": 359.0,
        "RAJ": 461.0,
        "KHL": 176.0,
        "BAR": 327.0,
    },
    "CTG-S": {
        "CTG-S": 0.0,
        "CTG-N": 25.0,
        "DHK-N": 264.0,
        "DHK-S": 264.0,
        "SYL": 359.0,
        "RAJ": 461.0,
        "KHL": 176.0,
        "BAR": 327.0,
    },
    "SYL": {
        "SYL": 0.0,
        "DHK-N": 241.0,
        "DHK-S": 241.0,
        "CTG-N": 359.0,
        "CTG-S": 359.0,
        "RAJ": 330.0,
        "KHL": 300.0,
        "BAR": 376.0,
    },
    "RAJ": {
        "RAJ": 0.0,
        "DHK-N": 245.0,
        "DHK-S": 245.0,
        "CTG-N": 461.0,
        "CTG-S": 461.0,
        "SYL": 330.0,
        "KHL": 281.0,
        "BAR": 192.0,
    },
    "KHL": {
        "KHL": 0.0,
        "DHK-N": 166.0,
        "DHK-S": 166.0,
        "CTG-N": 176.0,
        "CTG-S": 176.0,
        "SYL": 300.0,
        "RAJ": 281.0,
        "BAR": 175.0,
    },
    "BAR": {
        "BAR": 0.0,
        "DHK-N": 144.0,
        "DHK-S": 144.0,
        "CTG-N": 327.0,
        "CTG-S": 327.0,
        "SYL": 376.0,
        "RAJ": 192.0,
        "KHL": 175.0,
    },
}

MAX_SPEED_KMH = 120.0  # implausible if inferred speed > 120 km/h


def known_zones() -> Tuple[str, ...]:
    """All zone ids in the lookup table (for tests / schema validation)."""
    return tuple(_KM.keys())


def distance_km(a: str, b: str) -> float | None:
    """Symmetric km between two zones. None if either zone is unknown.

    Same-zone returns 0.0 (no anomaly from identical-zone travel).
    """
    if a == b:
        return 0.0
    row = _KM.get(a)
    if row is None:
        return None
    return row.get(b)
