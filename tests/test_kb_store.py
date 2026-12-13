"""Unit tests for Qdrant hybrid KBStore indexing, domain filtering, and embedded lock fallback."""

from __future__ import annotations

from pathlib import Path

from backend.graph.state import KBChunk
from mcp_server.kb_store import KBStore


def test_kb_store_index_counts_and_idempotency() -> None:
    store = KBStore(path=":memory:", embeddings="hash")
    counts_first = store.index()

    assert counts_first["chunks"] > 0
    assert store.count() == counts_first["chunks"]

    for expected_domain in (
        "trade_finance",
        "payments_standards",
        "regulatory",
        "open_banking",
        "delivery",
    ):
        assert counts_first.get(expected_domain, 0) > 0, (
            f"Expected >0 indexed chunks for domain {expected_domain!r}"
        )

    counts_second = store.index()
    assert counts_second["chunks"] == counts_first["chunks"]
    assert store.count() == counts_first["chunks"]


def test_kb_store_search_ranks_iso20022_and_excludes_sample_rfp_by_default() -> None:
    store = KBStore(path=":memory:", embeddings="hash")
    store.index()

    hits = store.search("pacs.008 MT103 migration", top_k=5)
    assert hits, "Expected search hits for ISO 20022 query"

    parsed_hits = [KBChunk.model_validate(h) for h in hits]
    top_sources = [h.source for h in parsed_hits[:3]]
    assert any("iso20022_swift_standards.md" in src for src in top_sources), (
        f"Expected iso20022_swift_standards.md in top 3 results, got {top_sources}"
    )

    # Default search must NEVER return sample_rfp chunks (prevents self-grounding)
    rfp_probe = store.search("TF-001 Bharat Mercantile LC issuance EDPMS", top_k=15)
    assert all(h["domain"] != "sample_rfp" for h in rfp_probe)


def test_kb_store_domain_filter_returns_only_requested_domain() -> None:
    store = KBStore(path=":memory:", embeddings="hash")
    store.index()

    reg_hits = store.search("RBI KYC AML payment data localization", domain_filter="regulatory", top_k=5)
    assert reg_hits, "Expected regulatory KB chunks"
    assert all(h["domain"] == "regulatory" for h in reg_hits)


def test_kb_store_lock_fallback_on_concurrent_embedded_path(tmp_path: Path) -> None:
    qdrant_dir = tmp_path / "qdrant"

    primary = KBStore(path=str(qdrant_dir), embeddings="hash")
    primary_counts = primary.index()
    assert primary_counts["chunks"] > 0
    assert primary.in_memory_fallback is False

    # Keep `primary` alive holding the local folder lock while opening `secondary`
    secondary = KBStore(path=str(qdrant_dir), embeddings="hash")
    if secondary.count() == 0:
        secondary.index()

    assert secondary.in_memory_fallback is True
    fallback_hits = secondary.search("pacs.008 MT103 migration", top_k=5)
    assert fallback_hits, "Expected in-memory fallback KBStore to return search hits"
    assert any("iso20022_swift_standards.md" in h["source"] for h in fallback_hits)
