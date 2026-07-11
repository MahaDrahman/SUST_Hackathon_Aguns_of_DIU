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
from pathlib import Path
from typing import Dict, List, Optional


REAL_CSV_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "data"
    / "fidfs_time_series_data-MFS Transactions.csv"
)


# Drop the 7 header junk rows + any blank / note / quote rows.
def _is_data_row(row: List[str]) -> bool:
    if not row or len(row) < 22:
        return False
    cell0 = row[0].strip()
    if (
        not cell0
        or cell0.startswith("Perio")
        or cell0.startswith(",")
        or cell0.startswith("Ban")
        or cell0.startswith("Sta")
        or cell0.startswith("e-B")
        or cell0.startswith("Mob")
        or cell0.startswith("Note")
        or cell0.startswith('"Note')
        or cell0[:3] in ("1.", "2.", "3.")
        or cell0.startswith("     ")
    ):
        return False
    try:
        float(row[1])
    except ValueError:
        return False
    return True


_MONTH_NAMES = {
    "January": 1,
    "February": 2,
    "March": 3,
    "April": 4,
    "May": 5,
    "June": 6,
    "July": 7,
    "August": 8,
    "September": 9,
    "October": 10,
    "November": 11,
    "December": 12,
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
    Sorted oldest -> newest.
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
        period = r[0].strip()  # e.g. "July'25"
        try:
            year = 2000 + int(period.split("'")[1])
            month_name = period.split("'")[0].strip()
            month = _MONTH_NAMES[month_name]
        except (IndexError, KeyError, ValueError):
            continue
        vals = [float(x) for x in r[1:]]
        months.append(
            {
                "period": period,
                "year": year,
                "month": month,
                "total_n": vals[0],
                "cash_in_n": vals[2],
                "cash_out_n": vals[4],
                "p2p_n": vals[6],
                "merchant_n": vals[8],
                "g2p_n": vals[10],
                "salary_n": vals[12],
                "talktime_n": vals[14],
                "utility_n": vals[16],
                "inward_remit_n": vals[18],
                "e_money_balance_m": vals[20],
            }
        )

    months.sort(key=lambda m: (m["year"], m["month"]))
    last_12 = months[-12:]

    def share(key):
        s = sum(m[key] for m in last_12)
        return s / sum(m["total_n"] for m in last_12)

    shares = {
        "cash_in": share("cash_in_n"),
        "cash_out": share("cash_out_n"),
        "p2p": share("p2p_n"),
        "merchant": share("merchant_n"),
        "g2p": share("g2p_n"),
        "salary": share("salary_n"),
        "talktime": share("talktime_n"),
        "utility": share("utility_n"),
        "inward_remit": share("inward_remit_n"),
    }

    # Flag months where total category shares sum to < 0.85 of total_n
    # — these are NAGAD-missing months. Mark them but keep them.
    flagged = []
    for m in months:
        sum_cats = sum(
            m[k]
            for k in (
                "cash_in_n",
                "cash_out_n",
                "p2p_n",
                "merchant_n",
                "g2p_n",
                "salary_n",
                "talktime_n",
                "utility_n",
                "inward_remit_n",
            )
        )
        coverage = sum_cats / max(m["total_n"], 1.0)
        if coverage < 0.85:
            flagged.append(m["period"])

    return {"months": months, "shares": shares, "flagged_months": flagged}
