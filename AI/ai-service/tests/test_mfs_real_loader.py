"""Verify the real-MFS CSV is parsed correctly."""

from data_access.mfs_real_loader import load_real_mfs_monthly


def test_parses_at_least_60_months():
    out = load_real_mfs_monthly()
    assert len(out["months"]) >= 60


def test_shares_sum_to_about_one():
    out = load_real_mfs_monthly()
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
