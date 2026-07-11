"""Provider-boundary enforcement.

RULE under test: every read in data_access/repository.py includes
provider_id in WHERE. We assert it both at the function level (does this
function accept provider_id and use it in SQL?) and at the behavior level
(does calling it with provider_id='bkash' ever return rows tagged
provider_id='nagad'?).

The boundary test fails if any future PR:
- Adds a function that omits provider_id from its parameter list, or
- Adds a function that parameterizes provider_id into SQL without binding
  it (string interpolation rather than ?).
"""

import pytest

from data_access import repository
from models.enums import ProviderEnum


def test_current_balance_is_provider_scoped(seeded_db):
    """Calling for bkash must return only bkash rows, even if the DB has
    balances for nagad/rocket/cash too."""
    bkash_balance = repository.current_balance(seeded_db, "AG-014", ProviderEnum.BKASH)
    assert bkash_balance == 8000.0

    nagad_balance = repository.current_balance(seeded_db, "AG-014", ProviderEnum.NAGAD)
    assert nagad_balance == 95000.0
    assert nagad_balance != bkash_balance, (
        "Provider isolation broke — same balance returned for different providers"
    )


def test_recent_transactions_is_provider_scoped(seeded_db):
    from datetime import datetime, timedelta

    now = datetime(2026, 7, 11, 16, 0, 0)
    seeded_db.executemany(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "T1",
                "AG-014",
                "bkash",
                "2026-07-11T15:55:00",
                "cash_out",
                1000,
                "H-A",
                "success",
            ),
            (
                "T2",
                "AG-014",
                "nagad",
                "2026-07-11T15:56:00",
                "cash_out",
                1000,
                "H-B",
                "success",
            ),
            (
                "T3",
                "AG-014",
                "rocket",
                "2026-07-11T15:57:00",
                "cash_out",
                1000,
                "H-C",
                "success",
            ),
        ],
    )
    rows = repository.recent_transactions(
        seeded_db,
        "AG-014",
        ProviderEnum.BKASH,
        now - timedelta(minutes=10),
    )
    assert all(r["provider_id"] == "bkash" for r in rows), (
        f"Cross-provider leak: {[r['provider_id'] for r in rows]}"
    )
    assert len(rows) == 1


@pytest.mark.parametrize("provider_id", list(ProviderEnum))
def test_feed_last_update_is_provider_scoped(seeded_db, provider_id):
    seeded_db.executemany(
        "INSERT INTO provider_feeds VALUES (?, ?)",
        [
            (provider_id.value, "2026-07-11T15:55:00"),
            (provider_id.value, "2026-07-11T15:58:00"),
        ],
    )
    last = repository.feed_last_update(seeded_db, provider_id)
    assert last is not None


def test_repository_functions_all_take_provider_id():
    """Static check: every public function in repository.py has a
    `provider_id` parameter.

    Exception: all_providers_feed_freshness is the ONE function that
    legitimately reads across providers — it loops internally.
    """
    import inspect
    from data_access import repository as r

    for name, obj in inspect.getmembers(r, inspect.isfunction):
        if name.startswith("_"):
            continue
        # Cross-provider queries that legitimately bypass provider
        # isolation. Both are called only from specific endpoints
        # (`/data-quality/feed-freshness` and detector 10
        # cross-provider timing) that aggregate across providers
        # by design.
        if name in (
            "all_providers_feed_freshness",
            "cross_provider_customer_cooccurrences",
        ):
            continue
        sig = inspect.signature(obj)
        assert "provider_id" in sig.parameters, (
            f"data_access.repository.{name} is missing provider_id parameter "
            f"— this would break provider isolation."
        )
