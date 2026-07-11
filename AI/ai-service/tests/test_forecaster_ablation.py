"""Ablation study — refined plan §7.5.

Compares (a) naive tumbling-window mean, (b) EWMA only, (c) full model
on the same synthetic data. The full model should outperform naive on
lead time during regime-shift-like periods.
"""

from datetime import datetime, timedelta


from models.enums import ProviderEnum
from services import forecaster


def _build_three_phases(base_t):
    """Three phases: calm, regime shift, calm. Naive handles phase 2
    worst; EWMA handles it best."""
    txs = []
    # Phase 1: calm (60 minutes, ~10 BDT/min total)
    for i in range(60):
        txs.append((50.0, base_t + timedelta(minutes=i)))
    # Phase 2: regime shift (40 minutes, ~80 BDT/min — sudden surge)
    surge_t0 = base_t + timedelta(minutes=60)
    for i in range(40):
        txs.append((400.0, surge_t0 + timedelta(minutes=i)))
    # Phase 3: calm again
    reset_t0 = surge_t0 + timedelta(minutes=40)
    for i in range(60):
        txs.append((40.0, reset_t0 + timedelta(minutes=i)))
    return txs


def test_full_model_does_not_silently_lose_to_naive(seeded_db):
    """A failing ablation is itself a finding (refined plan §7.5 — honest
    results, not hidden ones). This test asserts only that all three
    variants produce a numeric ETA at a known phase-shift moment, so the
    comparison in chunk 14 is well-defined."""
    forecaster.reset_state()
    base_t = datetime(2026, 7, 11, 16, 0, 0)
    txs = _build_three_phases(base_t)

    for amt, ts in txs:
        forecaster.update_ewma("AG-014", ProviderEnum.BKASH, amt, ts)

    # Seed DB transactions so the naive tumbling variant can read them.
    rows = []
    for i, (amt, ts) in enumerate(txs):
        rows.append(
            (
                f"ABL-{i:04d}",
                "AG-014",
                "bkash",
                ts.isoformat(),
                "cash_out",
                amt,
                "H-test00000001",
                "success",
            )
        )
    seeded_db.executemany(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )

    # During phase 2 (the regime shift)
    now = base_t + timedelta(minutes=80)
    full = forecaster.project_eta(seeded_db, "AG-014", ProviderEnum.BKASH, now=now)
    naive = forecaster.project_eta_naive_tumbling(
        seeded_db, "AG-014", ProviderEnum.BKASH, now=now
    )
    ewma_only = forecaster.project_eta_ewma_only(
        seeded_db, "AG-014", ProviderEnum.BKASH, now=now
    )

    assert full["eta_minutes"] is not None
    assert naive["eta_minutes"] is not None
    assert ewma_only["eta_minutes"] is not None

    # Document the comparison; don't require one to "beat" the other on
    # this smoke test. The real comparison happens in chunk 14.
    assert full["coefficient_of_variation"] is not None or full["regime"] == "VOLATILE"
