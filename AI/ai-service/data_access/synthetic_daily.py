"""Fast synthetic daily transaction data generator.

Replaces the slow hourly generator. Produces one row per (agent, provider,
day) — ~30 rows per agent per month instead of 720+ hourly rows.

The 24-hour profile is applied at prediction/inference time, not here.
"""

from __future__ import annotations

import hashlib
import math
import random
from datetime import datetime, timedelta
from typing import Dict, Optional

from .mfs_real_loader import load_real_mfs_monthly


WEEKEND_DAY_OF_WEEK = {4, 5}  # Friday + Saturday

AGENT_TIERS = {
    "small": {"share": 0.00002, "opening_balance_bdt": 20_000},
    "medium": {"share": 0.00010, "opening_balance_bdt": 80_000},
    "large": {"share": 0.00050, "opening_balance_bdt": 300_000},
    "super": {"share": 0.00100, "opening_balance_bdt": 800_000},
}


def _stable_hash(*parts) -> str:
    h = hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()
    return "H-" + h[:12]


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        return 31
    return (datetime(year, month + 1, 1) - datetime(year, month, 1)).days


def _day_weight(day_of_week: int, category: str) -> float:
    """Weekend lift for cash_out, flat for others."""
    is_weekend = day_of_week in WEEKEND_DAY_OF_WEEK
    if category == "cash_out":
        return 1.15 if is_weekend else 0.95
    if category == "cash_in":
        return 0.85 if is_weekend else 1.05
    return 1.0


def seed_month(
    conn,
    year: int,
    month: int,
    n_agents_per_tier: Optional[Dict[str, int]] = None,
    agents_provider_ids: Optional[tuple] = None,
    rng_seed: int = 42,
) -> int:
    """Seed one month with DAILY rows. Returns total rows written.

    Each (agent, provider, day) gets ONE row in transactions:
      - ts = day at 23:59:59 (end-of-day snapshot)
      - type = 'cash_out' (drain signal)
      - amount = daily_drain_amount (float, taka)
      - status = 'success'
    """
    if n_agents_per_tier is None:
        n_agents_per_tier = {"small": 30, "medium": 15, "large": 4, "super": 1}
    if agents_provider_ids is None:
        agents_provider_ids = ("bkash", "nagad", "rocket", "cash")

    r = random.Random(rng_seed)
    real = load_real_mfs_monthly()
    month_row = next(
        (m for m in real["months"] if m["year"] == year and m["month"] == month),
        None,
    )
    # Extrapolate beyond available data using last known month + growth trend
    if month_row is None:
        last = real["months"][-1]
        last_ym = (last["year"], last["month"])
        requested_ym = (year, month)
        if requested_ym <= last_ym:
            raise ValueError(
                f"No real month for {year}-{month:02d}; "
                f"available {real['months'][0]['period']} to "
                f"{real['months'][-1]['period']}"
            )
        # Months since last known data
        months_ahead = (year - last["year"]) * 12 + (month - last["month"])
        growth = 1.0 + 0.005 * months_ahead  # 0.5% monthly growth
        month_row = {
            "period": f"{year}-{month:02d} (extrapolated)",
            "year": year,
            "month": month,
            "total_n": last["total_n"] * growth,
            "cash_in_n": last["cash_in_n"] * growth,
            "cash_out_n": last["cash_out_n"] * growth,
            "p2p_n": last["p2p_n"] * growth,
            "merchant_n": last["merchant_n"] * growth,
            "g2p_n": last["g2p_n"] * growth,
            "salary_n": last["salary_n"] * growth,
            "talktime_n": last["talktime_n"] * growth,
            "utility_n": last["utility_n"] * growth,
            "inward_remit_n": last["inward_remit_n"] * growth,
            "e_money_balance_m": last["e_money_balance_m"] * growth,
        }

    shares = real["shares"]
    monthly_total_txns = month_row["total_n"]
    cash_out_share = shares["cash_out"]
    dim = _days_in_month(year, month)
    start_date = datetime(year, month, 1)

    rows = []
    balances = []
    agent_idx = 0
    total_written = 0

    for tier, count in n_agents_per_tier.items():
        tier_cfg = AGENT_TIERS[tier]
        for _ in range(count):
            for pid in agents_provider_ids:
                agent_id = f"AG-{agent_idx:03d}"
                agent_idx += 1

                # Monthly cash-out txns for this agent
                monthly_cash_out = max(
                    10, int(monthly_total_txns * tier_cfg["share"] * cash_out_share)
                )
                # Average amount per tx (lognormal)
                avg_amount = math.exp(r.gauss(8.7, 1.1))  # ~6000 taka
                # Monthly drain = count × avg_amount
                monthly_drain = monthly_cash_out * avg_amount

                opening = tier_cfg["opening_balance_bdt"] * (1.0 + r.uniform(-0.1, 0.1))
                total_drain = 0.0

                for d_off in range(dim):
                    day = start_date + timedelta(days=d_off)
                    dow = day.weekday()

                    # Day weight (weekend effect)
                    w = _day_weight(dow, "cash_out")
                    # Add daily noise
                    noise = r.uniform(0.8, 1.2)
                    daily_drain = (monthly_drain / dim) * w * noise

                    total_drain += daily_drain
                    ts_str = day.replace(hour=23, minute=59, second=59).isoformat(
                        sep=" "
                    )
                    tx_id = _stable_hash(agent_id, pid, ts_str, "daily_drain")
                    account_hash = _stable_hash(agent_id, pid, ts_str)

                    rows.append(
                        (
                            tx_id,
                            agent_id,
                            pid,
                            ts_str,
                            "cash_out",
                            round(daily_drain, 2),
                            account_hash,
                            "success",
                        )
                    )

                # Balance at end of month
                balances.append(
                    (
                        agent_id,
                        pid,
                        datetime(year, month, dim)
                        .replace(hour=23, minute=59, second=59)
                        .isoformat(sep=" "),
                        max(0.0, opening - total_drain * 0.05),
                    )
                )
                total_written += dim

    # Bulk insert transactions
    conn.executemany(
        "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    # Insert balances
    conn.executemany(
        "INSERT INTO balances(agent_id, provider_id, ts, current_balance) VALUES (?, ?, ?, ?)",
        balances,
    )
    # Provider feeds (daily snapshots, batch insert)
    feed_rows = [
        (pid, day.replace(hour=23, minute=59, second=59).isoformat(sep=" "))
        for pid in agents_provider_ids
        for d_off in range(dim)
        for day in [start_date + timedelta(days=d_off)]
    ]
    conn.executemany(
        "INSERT INTO provider_feeds VALUES (?, ?)",
        feed_rows,
    )
    conn.commit()
    return total_written
