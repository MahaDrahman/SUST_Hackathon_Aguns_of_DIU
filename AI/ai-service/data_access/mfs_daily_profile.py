"""Bangladesh daily-hours transaction profile.

24-hour weights summing to 1.0, derived from public MFS literature + the
Bangladesh Bank report's qualitative guidance ("evenings are busiest").

Three banking peaks are reflected:
  08:00-10:00  morning   (workers cash-out + G2P/salary disbursement)
  17:00-20:00  evening   (largest peak: day-wage cash-out, merchant
                          settlement, utility-bill pay-before-night)

A lunch dip around 12:00-13:30 and a near-zero 22:00-06:00 stretch.

The four profiles encoded here are CATEGORY-WEIGHTED: the same 24-hr
shape multiplied by a per-category modifier (cash_out is front-loaded
into peaks, utility is 18-21 dominant, etc.).

These weights are HARDCODED for the demo. In production, swap in
an empirical fit from real hourly data.
"""

from __future__ import annotations

from typing import Dict


# Base 24-hour shape, normalised to sum to 1.0.
# (loosely based on the canonical Bangladesh MFS-daily envelope)
_BASE_24H = [
    0.005,
    0.003,
    0.002,
    0.002,
    0.003,
    0.005,  # 00-05  late night flat
    0.012,
    0.030,
    0.075,
    0.085,
    0.060,
    0.045,  # 06-11  morning ramp + peak
    0.035,
    0.028,
    0.035,
    0.045,
    0.060,
    0.080,  # 12-17  lunch dip + afternoon ramp
    0.095,
    0.105,
    0.090,
    0.060,
    0.025,
    0.018,  # 18-23  evening peak + decay
]


def _normalise(weights):
    s = sum(weights)
    return [w / s for w in weights]


# Per-category profiles: each is the base shape multiplied by a 24-vector
# of category-specific modifiers, then re-normalised.
_CATEGORY_MODIFIERS = {
    # Cash-out: strongly front-loaded into morning + evening peaks.
    "cash_out": [
        0.5,
        0.4,
        0.3,
        0.3,
        0.4,
        0.5,  # 00-05  suppressed
        1.2,
        1.5,
        1.8,
        1.6,
        1.2,
        1.0,  # 06-11  morning cash-out surge
        0.8,
        0.7,
        0.9,
        1.0,
        1.3,
        1.5,  # 12-17  afternoon ramp
        1.7,
        1.5,
        1.0,
        0.6,
        0.4,
        0.3,  # 18-23  evening peak, decay
    ],
    # Cash-in: clusters evening (after merchant sales settle).
    "cash_in": [
        0.5,
        0.3,
        0.3,
        0.3,
        0.3,
        0.4,
        0.6,
        0.8,
        1.0,
        1.0,
        0.9,
        0.9,
        0.9,
        0.9,
        0.9,
        1.0,
        1.1,
        1.3,
        1.5,
        1.6,
        1.3,
        0.9,
        0.6,
        0.5,
    ],
    # P2P: mostly flat with evening tilt.
    "p2p": [
        0.6,
        0.4,
        0.3,
        0.3,
        0.4,
        0.5,
        0.7,
        0.8,
        0.9,
        0.9,
        0.9,
        0.9,
        0.9,
        0.9,
        1.0,
        1.0,
        1.1,
        1.2,
        1.3,
        1.4,
        1.2,
        1.0,
        0.7,
        0.6,
    ],
    # Merchant Payment: business hours 10-20.
    "merchant": [
        0.1,
        0.1,
        0.1,
        0.1,
        0.1,
        0.2,
        0.4,
        0.6,
        0.9,
        1.1,
        1.3,
        1.4,
        1.5,
        1.5,
        1.4,
        1.3,
        1.2,
        1.2,
        1.1,
        1.0,
        0.8,
        0.5,
        0.3,
        0.2,
    ],
    # G2P: disbursement-heavy, late morning + first of month spikes.
    "g2p": [
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.1,
        0.3,
        0.6,
        1.4,
        1.7,
        1.5,
        1.2,
        0.9,
        0.7,
        0.7,
        0.6,
        0.5,
        0.4,
        0.3,
        0.2,
        0.1,
        0.1,
        0.1,
        0.0,
    ],
    # Salary Disbursement: end-of-month spike, business hours.
    "salary": [
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.2,
        0.4,
        1.0,
        1.4,
        1.5,
        1.5,
        1.2,
        1.0,
        1.0,
        0.9,
        0.7,
        0.4,
        0.2,
        0.1,
        0.1,
        0.0,
        0.0,
        0.0,
    ],
    # Talktime: low-spread over daytime.
    "talktime": [
        0.3,
        0.2,
        0.1,
        0.1,
        0.2,
        0.3,
        0.5,
        0.7,
        0.9,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        0.9,
        0.8,
        0.7,
        0.6,
        0.4,
        0.3,
    ],
    # Utility Bill Payment: heavily spikes 18:00-21:00 (people paying
    # bills at night before cutoff).
    "utility": [
        0.1,
        0.1,
        0.0,
        0.0,
        0.1,
        0.2,
        0.3,
        0.4,
        0.5,
        0.5,
        0.5,
        0.5,
        0.4,
        0.4,
        0.4,
        0.5,
        0.7,
        1.3,
        1.9,
        2.2,
        2.1,
        1.5,
        0.8,
        0.4,
    ],
    # Inward Remittance: migrant-send money -> receiver; mid-day.
    "inward_remit": [
        0.2,
        0.1,
        0.1,
        0.1,
        0.1,
        0.2,
        0.4,
        0.6,
        0.9,
        1.0,
        1.1,
        1.2,
        1.3,
        1.2,
        1.1,
        1.1,
        1.0,
        0.9,
        0.7,
        0.5,
        0.4,
        0.3,
        0.2,
        0.2,
    ],
}


def hour_weights_for(category: str) -> list:
    """Returns a 24-element list of floats, summing to 1.0, representing
    the share of this category's daily transactions that fall in each
    hour."""
    base = _BASE_24H
    mod = _CATEGORY_MODIFIERS.get(category)
    if mod is None:
        return base
    return _normalise([b * m for b, m in zip(base, mod)])


def all_hour_profiles() -> Dict[str, list]:
    """Returns {category: 24-vec} for every category."""
    return {cat: hour_weights_for(cat) for cat in _CATEGORY_MODIFIERS.keys()}
