"""Generate synthetic hourly transactions anchored to real monthly MFS priors.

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
             cash_out: lognormal(mu=8.7, sigma=1.1, mean=6000 taka)
             cash_in:  lognormal(mu=8.5, sigma=1.0)
             p2p:      lognormal(mu=8.0, sigma=1.2)
             utility:  ~500-4000 taka (mostly small)
             others:   drawn from per-category fit
         - status: 96.5% success / 2.5% failed / 1.0% declined
            (synthetic baseline; Detector E fires when local rate > 2.5x)
"""

from __future__ import annotations

import hashlib
import math
import random
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from .mfs_daily_profile import hour_weights_for
from .mfs_real_loader import load_real_mfs_monthly


# Bangladesh weekends are Friday + Saturday.
WEEKEND_DAY_OF_WEEK = {4, 5}


# Category-specific amount distributions fit by hand to typical MFS
# values (lognormal mean / sigma). Public MFS reports place median
# cash-out around 3,000-5,000 taka with a long upper tail.
AMOUNT_DIST = {
    "cash_out": lambda r: _lognormal(r, mu=8.7, sigma=1.1),
    "cash_in": lambda r: _lognormal(r, mu=8.5, sigma=1.0),
    "p2p": lambda r: _lognormal(r, mu=8.0, sigma=1.2),
    "merchant": lambda r: _lognormal(r, mu=7.5, sigma=1.3),
    "g2p": lambda r: max(100.0, _lognormal(r, mu=9.5, sigma=0.7)),
    "salary": lambda r: max(5000.0, _lognormal(r, mu=10.5, sigma=0.6)),
    "talktime": lambda r: max(10.0, min(500.0, _lognormal(r, mu=4.5, sigma=0.7))),
    "utility": lambda r: max(50.0, min(8000.0, _lognormal(r, mu=7.0, sigma=1.0))),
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
    "cash_in": "cash_in",
    "p2p": "send",
    "merchant": "send",
    "g2p": "cash_in",
    "salary": "cash_in",
    "talktime": "send",
    "utility": "send",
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
    n_per_cat = {
        cat: max(1, int(target_total_txns * share))
        for cat, share in category_shares.items()
    }

    # 2. Spread per-category totals across days of the month.
    days_in_month = (
        (
            datetime(target_year, target_month + 1, 1)
            - datetime(target_year, target_month, 1)
        ).days
        if target_month < 12
        else 31
    )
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
                    hourly_rows.append(
                        (
                            tx_id,
                            agent_id,
                            provider_id,
                            ts.isoformat(sep=" "),
                            tx_type,
                            amount,
                            account_hash,
                            status,
                        )
                    )
    # 3. Bulk insert.
    conn.executemany(
        "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        hourly_rows,
    )
    return len(hourly_rows), sum(row[5] for row in hourly_rows)


# Agent roster: how to scale real national totals down to a per-agent share.
#
# Tier        | size_share | opening_balance_bdt
# ------------+------------+---------------------
# small       | 0.00002    | 20000
# medium      | 0.00010    | 80000
# large       | 0.00050    | 300000
# super       | 0.00100    | 800000
#
# In aggregate these four x 50 agents x 4 providers = 800 agents total,
# with monthly transactions per agent = 4-800 (small) to = 40,000
# (super). Adjust the multiplier in scenarios/seed config.
AGENT_TIERS = {
    "small": {"share": 0.00002, "opening_balance_bdt": 20_000},
    "medium": {"share": 0.00010, "opening_balance_bdt": 80_000},
    "large": {"share": 0.00050, "opening_balance_bdt": 300_000},
    "super": {"share": 0.00100, "opening_balance_bdt": 800_000},
}


def seed_month(
    conn,
    year: int,
    month: int,
    n_agents_per_tier: Optional[Dict[str, int]] = None,
    agents_provider_ids: Optional[Tuple[str, ...]] = None,
    rng_seed: int = 42,
):
    """Top-level entry. Seeds one month for all agents x providers.

    Writes:
      - transactions rows
      - balances snapshot (one row per (agent_id, provider_id, ts))
      - provider_feeds rows (one per provider, per ~3 minutes — typical
        MFS feed cadence)
    """
    if n_agents_per_tier is None:
        n_agents_per_tier = {"small": 30, "medium": 15, "large": 4, "super": 1}
    if agents_provider_ids is None:
        agents_provider_ids = ("bkash", "nagad", "rocket")

    r = random.Random(rng_seed)
    real = load_real_mfs_monthly()
    month_row = next(
        (m for m in real["months"] if m["year"] == year and m["month"] == month), None
    )
    if month_row is None:
        raise ValueError(
            f"No real month for {year}-{month:02d}; "
            f"available {real['months'][0]['period']} to "
            f"{real['months'][-1]['period']}"
        )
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
                opening = tier_cfg["opening_balance_bdt"] * (1.0 + r.uniform(-0.1, 0.1))
                n_tx, total_amount = _generate_for_agent_provider(
                    r,
                    conn,
                    agent_id,
                    pid,
                    target_year=year,
                    target_month=month,
                    target_total_txns=target_total,
                    category_shares=shares,
                    starting_balance=opening,
                )
                total_written += n_tx
                # Insert a balance row at end of month
                conn.execute(
                    "INSERT INTO balances(agent_id, provider_id, ts, current_balance)"
                    " VALUES (?, ?, ?, ?)",
                    (
                        agent_id,
                        pid,
                        datetime(year, month, 28).isoformat(sep=" "),
                        max(0.0, opening - total_amount * 0.05),
                    ),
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
