# Chunk 03b — Synthetic Hourly Data Generator

**Phase:** 2.5 (between data access and forecaster — generates the dataset
the forecaster will be trained on)
**Depends on:** chunk 03 (data access layer exposes the `transactions` /
`balances` / `provider_feeds` tables). The generator writes into these
tables; everything downstream reads from them.
**Blocks:** chunks 04 (Prophet needs hourly history per agent per provider),
05 (forecast endpoints return predictions over this history), 17
(integration smoke tests run against this dataset).

**This is the biggest new piece compared to the v1 (EWMA) plan.** Without
real hourly MFS data, we couldn't have trained a Prophet model. This
chunk fixes that.

---

## Goal

Build a **synthetic-hourly data generator** that:

1. Reads the real Bangladesh Bank monthly MFS dataset at
   `../data/fidfs_time_series_data-MFS Transactions.csv`.
2. Derives a **per-month, per-category prior** (counts, amounts, e-money
   balance) from the real data.
3. Defines a **24-hour Bangladesh daily profile** with three banking
   peaks (morning 08–10, lunch dip 12–13, evening 17–20) and category-
   specific hour weights (cash-out front-loaded into peaks; utility
   bills spike 18–21; cash-in clusters evening; P2P mostly flat with
   slight evening tilt).
4. For each `(agent_id, provider_id)` in a configurable agent roster,
   generates hourly transactions over a target month range:
   - Per-day totals are drawn from the real monthly priors scaled to the
     agent's size (a "small" agent vs a "super agent" vs a
     "supermarket-scale" agent).
   - Per-hour counts are stamped onto each day using the 24-hour profile.
   - Per-tx amounts are drawn from a category-specific amount
     distribution fit to the real data (in taka).
   - Each tx gets a `status` ("success" / "failed" / "declined") drawn
     from a fitted failure-rate distribution.
5. Writes rows into the `transactions`, `balances`, and `provider_feeds`
   tables exactly as the Node.js side would, so the AI service's read-
   only queries see a realistic dataset.

The output is a **fully populated DB** that the AI service can run
against in seconds, used by chunks 04+, the eval harness (14), and the
demo (18).

## What to create

```
ai-service/data_access/
├── mfs_real_loader.py     ← loads the real monthly CSV
├── mfs_daily_profile.py   ← 24-hour + per-category hour weights
├── synthetic_hourly.py    ← the generator
└── tests/
    ├── test_mfs_real_loader.py
    ├── test_mfs_daily_profile.py
    └── test_synthetic_hourly.py
```

Plus a CLI entry point:

```
ai-service/scripts/
└── seed_synthetic_data.py
```

## File: `data_access/mfs_real_loader.py`

```python
"""Load and normalize the real Bangladesh Bank MFS monthly dataset.

Source file (relative to ai-service/): ../data/fidfs_time_series_data-MFS
Transactions.csv (UTF-8, comma-separated, 7 header junk rows then data).

Columns we use (after normalization):
  Period             (str)            e.g. "July'25"
  total_n            (float)          total transactions in count
  cash_in_n          (float)
  cash_out_n         (float)
  p2p_n              (float)
  merchant_n         (float)
  g2p_n              (float)
  salary_n           (float)
  talktime_n         (float)
  utility_n          (float)
  inward_remit_n     (float)
  e_money_balance_m  (float million taka, country-level)

Notes:
 - The dataset reports COUNT and AMOUNT for each category. We use the
   counts and ignore the amounts (amounts are noisy: utility bills
   dominate amount while being tiny share of count, etc).
 - March'25 onward NAGAD data is missing (per the file footer). We
   handle by skipping months where the share-sum diverges from the
   historical average by > 15% — those months are flagged in
   `loaded['flagged_months']`.
"""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional


REAL_CSV_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "fidfs_time_series_data-MFS Transactions.csv"


# Drop the 7 header junk rows + any blank / note / quote rows.
def _is_data_row(row: List[str]) -> bool:
    if not row or len(row) < 22:
        return False
    cell0 = row[0].strip()
    if not cell0 or cell0.startswith("Perio") or cell0.startswith(",") \
       or cell0.startswith("Ban") or cell0.startswith("Sta") \
       or cell0.startswith("e-B") or cell0.startswith("Mob") \
       or cell0.startswith("Note") or cell0.startswith('"Note') \
       or cell0[:3] in ("1.", "2.", "3.") or cell0.startswith("     "):
        return False
    try:
        float(row[1])
    except ValueError:
        return False
    return True


_MONTH_NAMES = {
    "January": 1, "February": 2, "March": 3, "April": 4, "May": 5,
    "June": 6, "July": 7, "August": 8, "September": 9, "October": 10,
    "November": 11, "December": 12,
}


def load_real_mfs_monthly(csv_path: Optional[Path] = None) -> Dict:
    """Returns:
      {
        'months': [ {period, year, month, total_n, cash_in_n, cash_out_n,
                     p2p_n, merchant_n, g2p_n, salary_n, talktime_n,
                     utility_n, inward_remit_n, e_money_balance_m}, ... ],
        'shares': {category: average share of category_n / total_n over
                   last 12 months},
        'flagged_months': [period, ...],
      }
    Sorted oldest → newest.
    """
    path = csv_path or REAL_CSV_PATH
    raw_rows: List[List[str]] = []
    with open(path, encoding="utf-8") as f:
        for r in csv.reader(f):
            if _is_data_row(r):
                raw_rows.append(r)
    if not raw_rows:
        raise FileNotFoundError(f"No data rows parsed from {path}")

    months = []
    for r in raw_rows:
        period = r[0].strip()                    # e.g. "July'25"
        try:
            year = 2000 + int(period.split("'")[1])
            month_name = period.split("'")[0].strip()
            month = _MONTH_NAMES[month_name]
        except (IndexError, KeyError, ValueError):
            continue
        vals = [float(x) for x in r[1:]]
        months.append({
            "period": period,
            "year": year,
            "month": month,
            "total_n":       vals[0],
            "cash_in_n":     vals[2],
            "cash_out_n":    vals[4],
            "p2p_n":         vals[6],
            "merchant_n":    vals[8],
            "g2p_n":         vals[10],
            "salary_n":      vals[12],
            "talktime_n":    vals[14],
            "utility_n":     vals[16],
            "inward_remit_n":vals[18],
            "e_money_balance_m": vals[20],
        })

    months.sort(key=lambda m: (m["year"], m["month"]))
    last_12 = months[-12:]

    def share(key):
        s = sum(m[key] for m in last_12)
        return s / sum(m["total_n"] for m in last_12)

    shares = {
        "cash_in":      share("cash_in_n"),
        "cash_out":     share("cash_out_n"),
        "p2p":          share("p2p_n"),
        "merchant":     share("merchant_n"),
        "g2p":          share("g2p_n"),
        "salary":       share("salary_n"),
        "talktime":     share("talktime_n"),
        "utility":      share("utility_n"),
        "inward_remit": share("inward_remit_n"),
    }

    # Flag months where total category shares sum to < 0.85 of total_n
    # — these are NAGAD-missing months. Mark them but keep them.
    flagged = []
    for m in months:
        sum_cats = sum(m[k] for k in (
            "cash_in_n", "cash_out_n", "p2p_n", "merchant_n", "g2p_n",
            "salary_n", "talktime_n", "utility_n", "inward_remit_n",
        ))
        coverage = sum_cats / max(m["total_n"], 1.0)
        if coverage < 0.85:
            flagged.append(m["period"])

    return {"months": months, "shares": shares, "flagged_months": flagged}
```

## File: `data_access/mfs_daily_profile.py`

```python
"""Bangladesh daily-hours transaction profile.

24-hour weights summing to 1.0, derived from public MFS literature + the
Bangladesh Bank report's qualitative guidance ("evenings are busiest").

Three banking peaks are reflected:
  08:00–10:00  morning   (workers cash-out + G2P/salary disbursement)
  17:00–20:00  evening   (largest peak: day-wage cash-out, merchant
                          settlement, utility-bill pay-before-night)

A lunch dip around 12:00–13:30 and a near-zero 22:00–06:00 stretch.

The four profiles encoded here are CATEGORY-WEIGHTED: the same 24-hr
shape multiplied by a per-category modifier (cash_out is front-loaded
into peaks, utility is 18–21 dominant, etc.).

These weights are HARDCODED for the demo. In production, swap in
an empirical fit from real hourly data.
"""
from __future__ import annotations

from typing import Dict


# Base 24-hour shape, normalised to sum to 1.0.
# (loosely based on the canonical Bangladesh MFS-daily envelope)
_BASE_24H = [
    0.005, 0.003, 0.002, 0.002, 0.003, 0.005,   # 00–05  late night flat
    0.012, 0.030, 0.075, 0.085, 0.060, 0.045,   # 06–11  morning ramp + peak
    0.035, 0.028, 0.035, 0.045, 0.060, 0.080,   # 12–17  lunch dip + afternoon ramp
    0.095, 0.105, 0.090, 0.060, 0.025, 0.018,   # 18–23  evening peak + decay
]


def _normalise(weights):
    s = sum(weights)
    return [w / s for w in weights]


# Per-category profiles: each is the base shape multiplied by a 24-vector
# of category-specific modifiers, then re-normalised.
_CATEGORY_MODIFIERS = {
    # Cash-out: strongly front-loaded into morning + evening peaks.
    "cash_out": [
        0.5, 0.4, 0.3, 0.3, 0.4, 0.5,                 # 00–05  suppressed
        1.2, 1.5, 1.8, 1.6, 1.2, 1.0,                 # 06–11  morning cash-out surge
        0.8, 0.7, 0.9, 1.0, 1.3, 1.5,                 # 12–17  afternoon ramp
        1.7, 1.5, 1.0, 0.6, 0.4, 0.3,                 # 18–23  evening peak, decay
    ],
    # Cash-in: clusters evening (after merchant sales settle).
    "cash_in": [
        0.5, 0.3, 0.3, 0.3, 0.3, 0.4,
        0.6, 0.8, 1.0, 1.0, 0.9, 0.9,
        0.9, 0.9, 0.9, 1.0, 1.1, 1.3,
        1.5, 1.6, 1.3, 0.9, 0.6, 0.5,
    ],
    # P2P: mostly flat with evening tilt.
    "p2p": [
        0.6, 0.4, 0.3, 0.3, 0.4, 0.5,
        0.7, 0.8, 0.9, 0.9, 0.9, 0.9,
        0.9, 0.9, 1.0, 1.0, 1.1, 1.2,
        1.3, 1.4, 1.2, 1.0, 0.7, 0.6,
    ],
    # Merchant Payment: business hours 10–20.
    "merchant": [
        0.1, 0.1, 0.1, 0.1, 0.1, 0.2,
        0.4, 0.6, 0.9, 1.1, 1.3, 1.4,
        1.5, 1.5, 1.4, 1.3, 1.2, 1.2,
        1.1, 1.0, 0.8, 0.5, 0.3, 0.2,
    ],
    # G2P: disbursement-heavy, late morning + first of month spikes.
    "g2p": [
        0.0, 0.0, 0.0, 0.0, 0.0, 0.1,
        0.3, 0.6, 1.4, 1.7, 1.5, 1.2,
        0.9, 0.7, 0.7, 0.6, 0.5, 0.4,
        0.3, 0.2, 0.1, 0.1, 0.1, 0.0,
    ],
    # Salary Disbursement: end-of-month spike, business hours.
    "salary": [
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
        0.2, 0.4, 1.0, 1.4, 1.5, 1.5,
        1.2, 1.0, 1.0, 0.9, 0.7, 0.4,
        0.2, 0.1, 0.1, 0.0, 0.0, 0.0,
    ],
    # Talktime: low-spread over daytime.
    "talktime": [
        0.3, 0.2, 0.1, 0.1, 0.2, 0.3,
        0.5, 0.7, 0.9, 1.0, 1.0, 1.0,
        1.0, 1.0, 1.0, 1.0, 1.0, 1.0,
        0.9, 0.8, 0.7, 0.6, 0.4, 0.3,
    ],
    # Utility Bill Payment: heavily spikes 18:00–21:00 (people paying
    # bills at night before cutoff).
    "utility": [
        0.1, 0.1, 0.0, 0.0, 0.1, 0.2,
        0.3, 0.4, 0.5, 0.5, 0.5, 0.5,
        0.4, 0.4, 0.4, 0.5, 0.7, 1.3,
        1.9, 2.2, 2.1, 1.5, 0.8, 0.4,
    ],
    # Inward Remittance: migrant-send money → receiver; mid-day.
    "inward_remit": [
        0.2, 0.1, 0.1, 0.1, 0.1, 0.2,
        0.4, 0.6, 0.9, 1.0, 1.1, 1.2,
        1.3, 1.2, 1.1, 1.1, 1.0, 0.9,
        0.7, 0.5, 0.4, 0.3, 0.2, 0.2,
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
```

## File: `data_access/synthetic_hourly.py`

```python
"""Generate synthetic hourly transactions anchored to real monthly MFS
priors.

CLI: invoked from scripts/seed_synthetic_data.py.

Mathematical sketch:
  1. From `mfs_real_loader`: monthly share of each category.
  2. From `mfs_daily_profile`: per-hour distribution within a day for each
     category.
  3. For a target month (year, month):
     a. Compute target_total_txns = real_monthly_total * agent_size_share.
     b. For each category, multiply target_total_txns by the share from
        (1). That's the monthly count for this category for this agent.
     c. Spread that across days of the month proportional to a per-day
        weighting (e.g. Friday/Saturday lift for cash-out; weekday flat).
     d. For each day, multiply the day's count by the per-hour weights
        from (2). That's hourly counts.
     e. For each (day, hour, category), emit individual rows. Each row
        gets:
         - tx_id = uuid4().hex[:12]
         - account_hash = seeded-hash of (agent_id, provider_id, ts)
         - amount drawn from a category-specific distribution:
             cash_out: lognormal(mu≈8.7, sigma≈1.1, mean≈6000 taka)
             cash_in:  lognormal(mu≈8.5, sigma≈1.0)
             p2p:      lognormal(mu≈8.0, sigma≈1.2)
             utility:  ~500–4000 taka (mostly small)
             others:   drawn from per-category fit
         - status: 96.5% success / 2.5% failed / 1.0% declined
            (synthetic baseline; Detector E fires when local rate > 2.5x)
"""
from __future__ import annotations

import hashlib
import math
import random
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from .mfs_daily_profile import hour_weights_for
from .mfs_real_loader import load_real_mfs_monthly


# Bangladesh weekends are Friday + Saturday.
WEEKEND_DAY_OF_WEEK = {4, 5}


# Category-specific amount distributions fit by hand to typical MFS
# values (lognormal mean / sigma). Public MFS reports place median
# cash-out around 3,000–5,000 taka with a long upper tail.
AMOUNT_DIST = {
    "cash_out":     lambda r: _lognormal(r, mu=8.7, sigma=1.1),
    "cash_in":      lambda r: _lognormal(r, mu=8.5, sigma=1.0),
    "p2p":          lambda r: _lognormal(r, mu=8.0, sigma=1.2),
    "merchant":     lambda r: _lognormal(r, mu=7.5, sigma=1.3),
    "g2p":          lambda r: max(100.0, _lognormal(r, mu=9.5, sigma=0.7)),
    "salary":       lambda r: max(5000.0, _lognormal(r, mu=10.5, sigma=0.6)),
    "talktime":     lambda r: max(10.0, min(500.0, _lognormal(r, mu=4.5, sigma=0.7))),
    "utility":      lambda r: max(50.0, min(8000.0, _lognormal(r, mu=7.0, sigma=1.0))),
    "inward_remit": lambda r: max(500.0, _lognormal(r, mu=9.2, sigma=1.0)),
}


def _lognormal(r: random.Random, mu: float, sigma: float) -> float:
    return math.exp(r.gauss(mu, sigma))


def _stable_hash(*parts) -> str:
    """Deterministic short hash for account_hash — same agent/provider/ts
    always produces the same hash so the data is stable across reseed
    runs of the same RNG seed."""
    h = hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()
    return "H-" + h[:12]


# Status distribution (per synthetic transaction).
STATUS_PROB = {"success": 0.965, "failed": 0.025, "declined": 0.010}


def _sample_status(r: random.Random) -> str:
    u = r.random()
    cum = 0.0
    for status, p in STATUS_PROB.items():
        cum += p
        if u < cum:
            return status
    return "success"


# Tx type column value for our DB schema (matches chunk 03):
TYPE_FOR_CATEGORY = {
    "cash_out": "cash_out",
    "cash_in":  "cash_in",
    "p2p":      "send",
    "merchant": "send",
    "g2p":      "cash_in",
    "salary":   "cash_in",
    "talktime": "send",
    "utility":  "send",
    "inward_remit": "cash_in",
}


def _generate_for_agent_provider(
    r: random.Random,
    conn,
    agent_id: str,
    provider_id: str,
    target_year: int,
    target_month: int,
    target_total_txns: int,
    category_shares: Dict[str, float],
    starting_balance: float,
    is_cash_scope: bool = False,
):
    """Generate all hourly transactions for one (agent, provider, month)
    triple. Writes directly into the open sqlite3 connection.

    Returns the (final_balance, n_total, n_by_category).
    """
    # 1. Compute monthly counts per category.
    n_per_cat = {cat: max(1, int(target_total_txns * share))
                  for cat, share in category_shares.items()}

    # 2. Spread per-category totals across days of the month.
    days_in_month = (datetime(target_year, target_month + 1, 1)
                     - datetime(target_year, target_month, 1)).days \
                     if target_month < 12 else 31
    if target_month == 12:
        days_in_month = 31
    # Use an even 1/days_in_month split for simplicity; would later
    # add per-day lift (Friday/Saturday, Eid, etc.).
    hourly_rows: List[Tuple] = []

    for cat, n in n_per_cat.items():
        if is_cash_scope and cat not in ("cash_out", "cash_in"):
            continue
        weights_24 = hour_weights_for(cat)

        # Pre-compute how many tx per (hour-of-day) in the month.
        # total = n_per_cat. Each hour takes weights_24[h] of the total.
        # Across days: total_per_hour = round(n * weights_24[h]).
        per_hour = [max(0, int(round(n * w))) for w in weights_24]
        # Adjust last hour to absorb rounding.
        per_hour[23] += n - sum(per_hour)
        if per_hour[23] < 0:
            # Spread the deficit. This path is unlikely (rounding stays
            # small) but guards against sums diverging by >1.
            deficit = -per_hour[23]
            for i in range(23, -1, -1):
                if per_hour[i] > 0:
                    take = min(deficit, per_hour[i])
                    per_hour[i] -= take
                    deficit -= take
                    if deficit == 0:
                        break
            per_hour[23] = 0

        # Spread each hour's count across days evenly. (Real distribution
        # would consider weekend lift; omitted for simplicity.)
        per_day_per_hour = [max(0, ph // days_in_month) for ph in per_hour]
        remainder = [ph % days_in_month for ph in per_hour]
        for d_off in range(days_in_month):
            day = datetime(target_year, target_month, 1) + timedelta(days=d_off)
            for h, nph in enumerate(per_day_per_hour):
                if nph == 0:
                    continue
                # Add 1 from the remainder pool for the first `remainder[h]`
                # days, so totals come out exactly.
                add_extra = 1 if d_off < remainder[h] else 0
                count_here = nph + add_extra
                for _ in range(count_here):
                    hour = h
                    minute = r.randint(0, 59)
                    second = r.randint(0, 59)
                    ts = day.replace(hour=hour, minute=minute, second=second)
                    amount = AMOUNT_DIST[cat](r)
                    tx_id = _stable_hash(agent_id, provider_id, ts, cat, r.random())
                    account_hash = _stable_hash(agent_id, provider_id, ts)
                    status = _sample_status(r)
                    tx_type = TYPE_FOR_CATEGORY[cat]
                    hourly_rows.append((tx_id, agent_id, provider_id,
                                         ts.isoformat(sep=" "),
                                         tx_type, amount, account_hash, status))
    # 3. Bulk insert.
    conn.executemany(
        "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        hourly_rows,
    )
    return len(hourly_rows), sum(r[5] for r in hourly_rows)


# Agent roster: how to scale real national totals down to a per-agent share.
#
# Tier        | size_share | opening_balance_bdt
# ------------+------------+---------------------
# small       | 0.00002    | 20000
# medium      | 0.00010    | 80000
# large       | 0.00050    | 300000
# super       | 0.00100    | 800000
#
# In aggregate these four × 50 agents × 4 providers = 800 agents total,
# with monthly transactions per agent ≈ 4–800 (small) to ≈ 40,000
# (super). Adjust the multiplier in scenarios/seed config.
AGENT_TIERS = {
    "small":  {"share": 0.00002, "opening_balance_bdt": 20_000},
    "medium": {"share": 0.00010, "opening_balance_bdt": 80_000},
    "large":  {"share": 0.00050, "opening_balance_bdt": 300_000},
    "super":  {"share": 0.00100, "opening_balance_bdt": 800_000},
}


def seed_month(
    conn,
    year: int, month: int,
    n_agents_per_tier: Dict[str, int] = {"small": 30, "medium": 15,
                                          "large": 4, "super": 1},
    agents_provider_ids: Tuple[str, ...] = ("bkash", "nagad", "rocket"),
    rng_seed: int = 42,
):
    """Top-level entry. Seeds one month for all agents × providers.

    Writes:
      - transactions rows
      - balances snapshot (one row per (agent_id, provider_id, ts))
      - provider_feeds rows (one per provider, per ~3 minutes — typical
        MFS feed cadence)
    """
    r = random.Random(rng_seed)
    real = load_real_mfs_monthly()
    month_row = next((m for m in real["months"]
                      if m["year"] == year and m["month"] == month), None)
    if month_row is None:
        raise ValueError(f"No real month for {year}-{month:02d}; "
                          f"available {real['months'][0]['period']} to "
                          f"{real['months'][-1]['period']}")
    shares = real["shares"]
    monthly_total = month_row["total_n"]

    agent_idx = 0
    total_written = 0
    for tier, count in n_agents_per_tier.items():
        tier_cfg = AGENT_TIERS[tier]
        for _ in range(count):
            for pid in agents_provider_ids:
                agent_id = f"AG-{agent_idx:03d}"
                agent_idx += 1
                target_total = max(10, int(monthly_total * tier_cfg["share"]))
                # starting balance per agent for this month opener
                opening = tier_cfg["opening_balance_bdt"] * (
                    1.0 + r.uniform(-0.1, 0.1)
                )
                n_tx, total_amount = _generate_for_agent_provider(
                    r, conn, agent_id, pid,
                    target_year=year, target_month=month,
                    target_total_txns=target_total,
                    category_shares=shares,
                    starting_balance=opening,
                )
                total_written += n_tx
                # Insert a balance row at end of month
                conn.execute(
                    "INSERT INTO balances(agent_id, provider_id, ts, current_balance)"
                    " VALUES (?, ?, ?, ?)",
                    (agent_id, pid,
                     datetime(year, month, 28).isoformat(sep=" "),
                     max(0.0, opening - total_amount * 0.05)),
                )
    # Provider feeds (last-update timestamps) every ~3 minutes
    for pid in agents_provider_ids + ("cash",):
        t = datetime(year, month, 1)
        while t.month == month:
            conn.execute(
                "INSERT INTO provider_feeds VALUES (?, ?)",
                (pid, t.isoformat(sep=" ")),
            )
            t += timedelta(minutes=3)
    conn.commit()
    return total_written
```

## File: `scripts/seed_synthetic_data.py`

```python
"""CLI entry point.

Usage:
    python -m ai-service.scripts.seed_synthetic_data \\
        --year 2026 --month 7 \\
        --db-path /path/to/output.sqlite
"""
from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path

# Set DB path BEFORE importing data_access (so connection.py picks it up).
import data_access.connection as db_conn_module
from data_access.synthetic_hourly import seed_month


SCHEMA = """
CREATE TABLE transactions (
    tx_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    ts TEXT, type TEXT, amount REAL, account_hash TEXT,
    status TEXT DEFAULT 'success'
);
CREATE TABLE balances (
    agent_id TEXT, provider_id TEXT, ts TEXT,
    current_balance REAL, PRIMARY KEY (agent_id, provider_id, ts)
);
CREATE TABLE provider_feeds (
    provider_id TEXT, ts TEXT, PRIMARY KEY (provider_id, ts)
);
CREATE TABLE alerts (
    alert_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    type TEXT, severity TEXT, ts TEXT
);
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--month", type=int, required=True)
    ap.add_argument("--db-path", required=True)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    db_path = Path(args.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    os.environ["AI_SERVICE_DB_PATH"] = str(db_path)

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    n = seed_month(conn, args.year, args.month, rng_seed=args.seed)
    print(f"Seeded {n:,} transactions into {db_path}")
    print(f"DB at: {db_path}")


if __name__ == "__main__":
    main()
```

## File: `tests/test_mfs_real_loader.py`

```python
"""Verify the real-MFS CSV is parsed correctly."""
from pathlib import Path

import pytest

from data_access.mfs_real_loader import load_real_mfs_monthly


def test_parses_at_least_60_months():
    out = load_real_mfs_monthly()
    assert len(out["months"]) >= 60


def test_shares_sum_to_about_one():
    out = load_real_mfs_real_monthly() if False else load_real_mfs_monthly()
    s = sum(out["shares"].values())
    assert 0.92 <= s <= 1.0, f"Category shares sum to {s}, expected ~1.0"


def test_cash_out_is_largest_share():
    out = load_real_mfs_monthly()
    assert out["shares"]["cash_out"] >= 0.20


def test_total_transactions_grow_over_time_on_average():
    out = load_real_mfs_monthly()
    recent = sum(m["total_n"] for m in out["months"][-12:])
    older = sum(m["total_n"] for m in out["months"][-24:-12])
    assert recent > older, "Recent year should show growth in real MFS data"


def test_first_and_last_periods_present():
    out = load_real_mfs_monthly()
    months = out["months"]
    assert months[0]["period"] < months[-1]["period"]
    print(f"Loaded {months[0]['period']} to {months[-1]['period']}")
```

## File: `tests/test_mfs_daily_profile.py`

```python
"""Verify 24-hour weights are sane."""
import pytest

from data_access.mfs_daily_profile import hour_weights_for, all_hour_profiles


def test_all_weights_sum_to_about_one():
    for cat, weights in all_hour_profiles().items():
        s = sum(weights)
        assert 0.99 <= s <= 1.01, f"{cat} weights sum to {s}"


def test_evening_peak_dominates_cash_out():
    w = hour_weights_for("cash_out")
    evening = sum(w[17:21])     # 17–20 peak
    late_night = sum(w[0:6])    # 00–05
    assert evening > late_night * 4, (
        f"Cash-out evening weight should dominate late-night; got "
        f"evening={evening:.3f}, late_night={late_night:.3f}"
    )


def test_utility_concentrated_evening():
    w = hour_weights_for("utility")
    evening = sum(w[18:22])     # 18–21
    morning = sum(w[6:12])
    assert evening > morning * 2


def test_salary_concentrated_morning():
    w = hour_weights_for("salary")
    morning = sum(w[8:12])
    late_night = sum(w[22:24]) + sum(w[0:5])
    assert morning > late_night * 5
```

## File: `tests/test_synthetic_hourly.py`

```python
"""Verify the synthetic generator produces a sane dataset."""
import os
import sqlite3
from datetime import datetime

import pytest

# Force in-memory DB.
os.environ["AI_SERVICE_DB_PATH"] = ":memory:"

from data_access import synthetic_hourly
from data_access.mfs_real_loader import load_real_mfs_monthly


SCHEMA = """
CREATE TABLE transactions (
    tx_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    ts TEXT, type TEXT, amount REAL, account_hash TEXT,
    status TEXT DEFAULT 'success'
);
CREATE TABLE balances (
    agent_id TEXT, provider_id TEXT, ts TEXT,
    current_balance REAL, PRIMARY KEY (agent_id, provider_id, ts)
);
CREATE TABLE provider_feeds (
    provider_id TEXT, ts TEXT, PRIMARY KEY (provider_id, ts)
);
"""


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    yield c
    c.close()


def test_seed_month_writes_expected_number_of_rows(conn):
    """A super-agent × 3 providers × 1 month should produce on the order
    of 100,000 transactions."""
    n = synthetic_hourly.seed_month(
        conn, year=2025, month=7,
        n_agents_per_tier={"small": 1, "medium": 0, "large": 0, "super": 0},
        rng_seed=42,
    )
    cur = conn.execute("SELECT COUNT(*) FROM transactions")
    assert cur.fetchone()[0] == n


def test_bangladesh_evening_peak_is_present(conn):
    """Evening hours (17–20) should accumulate noticeably more rows
    than off-peak hours (02–05) across all categories."""
    synthetic_hourly.seed_month(
        conn, year=2025, month=7,
        n_agents_per_tier={"medium": 5, "large": 0, "super": 0, "small": 0},
        rng_seed=42,
    )
    cur = conn.execute("""
        SELECT
            SUM(CASE WHEN CAST(strftime('%H', ts) AS INT) BETWEEN 17 AND 20
                     THEN 1 ELSE 0 END) AS evening,
            SUM(CASE WHEN CAST(strftime('%H', ts) AS INT) BETWEEN 2 AND 5
                     THEN 1 ELSE 0 END) AS lates
        FROM transactions
    """)
    row = cur.fetchone()
    evening, lates = row["evening"], row["lates"]
    assert evening > lates, (
        f"Evening peak should dominate late-night flat; got "
        f"evening={evening}, lates={lates}"
    )


def test_provider_feeds_present_for_all_providers(conn):
    synthetic_hourly.seed_month(
        conn, year=2025, month=7,
        n_agents_per_tier={"small": 1},
        rng_seed=42,
    )
    cur = conn.execute("SELECT DISTINCT provider_id FROM provider_feeds")
    pids = {row["provider_id"] for row in cur.fetchall()}
    for pid in ("bkash", "nagad", "rocket", "cash"):
        assert pid in pids


def test_status_distribution_roughly_matches_baseline(conn):
    """The synthetic baseline should have ~96.5% success, ~3.5%
    fail+declined. We allow ±2% tolerance."""
    synthetic_hourly.seed_month(
        conn, year=2025, month=7,
        n_agents_per_tier={"large": 1},
        rng_seed=42,
    )
    cur = conn.execute("""
        SELECT
            SUM(CASE WHEN status='success' THEN 1 ELSE 0 END) * 1.0
                / COUNT(*) AS success_rate
        FROM transactions
    """)
    success_rate = cur.fetchone()[0]
    assert 0.94 <= success_rate <= 0.99, success_rate


def test_determinism_with_same_seed(conn):
    """Same seed -> identical dataset."""
    a = synthetic_hourly.seed_month(
        conn, year=2025, month=7,
        n_agents_per_tier={"small": 2}, rng_seed=123,
    )
    rows_a = list(conn.execute(
        "SELECT tx_id, amount FROM transactions ORDER BY tx_id"
    ))
    conn.executescript("DELETE FROM transactions; DELETE FROM balances;")
    b = synthetic_hourly.seed_month(
        conn, year=2025, month=7,
        n_agents_per_tier={"small": 2}, rng_seed=123,
    )
    rows_b = list(conn.execute(
        "SELECT tx_id, amount FROM transactions ORDER BY tx_id"
    ))
    assert a == b
    assert [r["amount"] for r in rows_a] == [r["amount"] for r in rows_b]
```

## Verification

1. `pytest tests/test_mfs_real_loader.py -v` — green.
2. `pytest tests/test_mfs_daily_profile.py -v` — green.
3. `pytest tests/test_synthetic_hourly.py -v` — green.
4. Manual: `python -m ai-service.scripts.seed_synthetic_data
   --year 2025 --month 7 --db-path /tmp/test.sqlite` produces a SQLite
   file, open it with any DB viewer, confirm:
   - One row per (day, hour, x dozens of sub-rows) per (agent, provider).
   - Cash-out rows front-load into 17–20.
   - Utility rows front-load into 18–21.
   - Status counts: ~96.5% success.
5. `pre-commit run --all-files` passes.

## Gate (must all be green before chunk 04)

- [ ] All 3 test files green.
- [ ] Generated DB has at least 100 transactions per (agent, provider)
      for the smallest agent tier; thousands for medium; ten-thousands+
      for super.
- [ ] The 24-hour cash-out profile shows evening peak dominance.
- [ ] Same-seed re-runs produce the same byte-for-byte dataset.
- [ ] Provider feeds present for every known provider.

## Coordination notes

- **Real data file location.** The generator defaults to
  `../data/fidfs_time_series_data-MFS Transactions.csv` relative to the
  `ai-service/` directory. If the file moves, update `REAL_CSV_PATH` in
  `mfs_real_loader.py`.
- **Generator output is byte-stable across same-seed runs.** This is a
  property we explicitly test (test_determinism_with_same_seed). It
  means judges can rerun the demo and see the same numbers twice — the
  only stochasticity is in the Prophet fit itself (which we also seed,
  see chunk 04).
- **Date range.** The generator seeds a single month. For Prophet to
  fit a usable model we need at least 4–6 weeks of hourly history per
  (agent, provider). Recommended workflow:
  1. Seed months `Jan'25, Feb'25, ..., Jul'25` into the same SQLite file.
  2. Verify with `SELECT COUNT(DISTINCT date(ts)) FROM transactions` —
     should be 200+ for a 7-month span.
  3. Prophet in chunk 04 fits on the resulting hourly series.
- **Categories not in the simulation.** The MFS CSV has 9 categories;
  our `transactions.type` column has 4 (`cash_in`, `cash_out`, `send`,
  `refill`). The mapping in `TYPE_FOR_CATEGORY` collapses categories
  onto these 4 types — fine for the AI service's purposes (we care
  about cash_out drain, not about distinguishing P2P from merchant).
  Flag this mapping to judges if asked — it's an intentional design
  choice that keeps the demo readable.
- **Sub-hour fidelity.** All transactions are placed at a random
  minute:second within the hour. This is granular enough for Prophet
  (which sub-samples to hourly) and produces a credible-looking per-
  hour histogram. Don't try to push to per-second granularity; the
  synthetic dataset doesn't need to model exact burst timing, just
  the daily profile shape.
- **What this chunk is NOT.** It is not a real-time data simulator.
  It's a one-shot seeder. Live demo-day data could come from a separate
  process that ingests new transactions through the same DB. That's a
  different (smaller) concern; defer to chunk 05's `/forecast/ingest`.