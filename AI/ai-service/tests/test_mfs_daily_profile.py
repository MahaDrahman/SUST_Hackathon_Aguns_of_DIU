"""Verify 24-hour weights are sane."""

from data_access.mfs_daily_profile import hour_weights_for, all_hour_profiles


def test_all_weights_sum_to_about_one():
    for cat, weights in all_hour_profiles().items():
        s = sum(weights)
        assert 0.99 <= s <= 1.01, f"{cat} weights sum to {s}"


def test_evening_peak_dominates_cash_out():
    w = hour_weights_for("cash_out")
    evening = sum(w[17:21])  # 17-20 peak
    late_night = sum(w[0:6])  # 00-05
    assert evening > late_night * 4, (
        f"Cash-out evening weight should dominate late-night; got "
        f"evening={evening:.3f}, late_night={late_night:.3f}"
    )


def test_utility_concentrated_evening():
    w = hour_weights_for("utility")
    evening = sum(w[18:22])  # 18-21
    morning = sum(w[6:12])
    assert evening > morning * 2


def test_salary_concentrated_morning():
    w = hour_weights_for("salary")
    morning = sum(w[8:12])
    late_night = sum(w[22:24]) + sum(w[0:5])
    assert morning > late_night * 5
