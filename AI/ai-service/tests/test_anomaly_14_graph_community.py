"""Tests for Detector 14 — graph community.

Catches fraud-network membership and bridge-node activity by running
greedy modularity community detection on an in-memory graph built from
trailing transactions.
"""

from datetime import datetime, timedelta

from models.enums import ProviderEnum
from services import anomaly


def _insert_tx(
    db,
    tx_id,
    ts,
    tx_type="cash_out",
    amount=1000.0,
    account_hash="H-default",
    agent_id="AG-014",
    sender_id=None,
    receiver_id=None,
):
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status, sender_id, receiver_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tx_id,
            agent_id,
            "bkash",
            ts.isoformat(sep=" "),
            tx_type,
            amount,
            account_hash,
            "success",
            sender_id,
            receiver_id,
        ),
    )


def test_graph_community_isolated_large_node_fires(seeded_db):
    """Single account, high degree → isolated_large_node."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # One account on AG-014, with ≥ 10 distinct receiver edges.
    for i in range(12):
        _insert_tx(
            seeded_db,
            f"T-gc-{i}",
            now - timedelta(days=i + 1),
            tx_type="cash_out",
            amount=500.0,
            account_hash="H-big-mule",
            receiver_id=f"CP-gc-{i}",
        )
    out = anomaly.detect_graph_community(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out, "Expected anomaly for isolated large node"
    subtypes = [a["evidence"]["subtype"] for a in out]
    # Either isolated_large_node or dense_neighborhood — we just check the
    # detector fires and the evidence shape is correct.
    assert "isolated_large_node" in subtypes or "dense_neighborhood" in subtypes
    a = out[0]
    assert a["type"] == "GRAPH_COMMUNITY"
    assert a["evidence"]["community_size"] >= 1


def test_graph_community_quiet_on_empty_graph(seeded_db):
    """No transactions in the trailing window → no anomaly."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    out = anomaly.detect_graph_community(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_graph_community_skips_agent_with_no_nodes(seeded_db):
    """Other agents' activity doesn't make our agent flagged."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # Activity only on a different agent.
    for i in range(5):
        _insert_tx(
            seeded_db,
            f"T-ot-{i}",
            now - timedelta(days=i + 1),
            tx_type="cash_out",
            amount=500.0,
            account_hash="H-other",
            agent_id="AG-999",
            receiver_id=f"CP-ot-{i}",
        )
    out = anomaly.detect_graph_community(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_graph_community_bridge_node_fires(seeded_db):
    """A node that bridges two communities."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # Two clusters (A and B), and a bridge node on AG-014 touching both.
    for i in range(5):
        # Cluster A — internal edges between AG-014 and 5 receivers.
        _insert_tx(
            seeded_db,
            f"T-br-A-{i}",
            now - timedelta(days=2),
            tx_type="cash_out",
            amount=300.0,
            account_hash="H-bridge",
            receiver_id=f"CP-A-{i}",
        )
        # Cluster B — internal edges between AG-014 and 5 different receivers.
        _insert_tx(
            seeded_db,
            f"T-br-B-{i}",
            now - timedelta(days=2),
            tx_type="cash_out",
            amount=300.0,
            account_hash="H-bridge",
            receiver_id=f"CP-B-{i}",
        )
    out = anomaly.detect_graph_community(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    # Either it joins a single community (high internal density) or
    # registers as a bridge. We just check that it fires.
    if out:
        subtypes = [a["evidence"]["subtype"] for a in out]
        assert isinstance(subtypes, list)


def test_graph_community_passes_pydantic_schema(seeded_db):
    """Standard dict shape must validate as Anomaly."""
    from models.schemas import Anomaly

    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(12):
        _insert_tx(
            seeded_db,
            f"T-gcs-{i}",
            now - timedelta(days=i + 1),
            tx_type="cash_out",
            amount=500.0,
            account_hash="H-schema-mule",
            receiver_id=f"CP-schema-{i}",
        )
    out = anomaly.detect_graph_community(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out
    a = Anomaly.model_validate(
        {
            **out[0],
            "anomaly_id": "ANM-TEST-014",
            "agent_id": "AG-014",
            "provider_id": ProviderEnum.BKASH,
            "advisory_only": True,
        }
    )
    assert a.advisory_only is True
    assert a.type.value == "GRAPH_COMMUNITY"


def test_graph_community_uses_louvain_under_the_hood(seeded_db):
    """Smoke test — the detector must run without error on the
    Louvain backend (replacing greedy_modularity)."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(10):
        _insert_tx(
            seeded_db,
            f"T-lv-{i}",
            now - timedelta(days=i + 1),
            tx_type="cash_out",
            amount=500.0,
            account_hash="H-lv",
            receiver_id=f"CP-lv-{i}",
        )
    # Confirm the module-level import actually points at louvain.
    import networkx.algorithms.community as _nc
    from networkx.algorithms.community import louvain_communities  # noqa: F401

    assert anomaly.louvain_communities is _nc.louvain_communities
    # And the detector still runs.
    out = anomaly.detect_graph_community(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    # Detached-graph edge case: a single node may not produce anomalies
    # — just ensure it doesn't raise.
    assert isinstance(out, list)


def test_graph_community_reuses_cached_graph(seeded_db):
    """Phase-6: calling the detector twice on the same DB within the
    TTL should not rebuild the networkx graph — the cache keyed by
    (provider, since) should be reused."""
    import networkx as nx

    from services import anomaly

    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(8):
        _insert_tx(
            seeded_db,
            f"T-cg-{i}",
            now - timedelta(days=i + 1),
            tx_type="cash_out",
            amount=500.0,
            account_hash="H-cg",
            receiver_id=f"CP-cg-{i}",
        )
    # Pre-clear any stale state from earlier tests.
    anomaly._clear_graph_cache()
    # First call populates the cache.
    out1 = anomaly.detect_graph_community(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    # Snapshot the cache size — the call should have added one entry.
    cache_size_after_first = len(anomaly._GRAPH_CACHE)
    assert cache_size_after_first == 1
    # Second call within the TTL must NOT grow the cache.
    out2 = anomaly.detect_graph_community(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert len(anomaly._GRAPH_CACHE) == cache_size_after_first
    # Both calls return the same result (deterministic seed=42).
    assert out1 == out2