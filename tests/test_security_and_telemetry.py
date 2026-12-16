"""Security, PII redaction telemetry, token tracking, and checkpointed threads tests."""

from __future__ import annotations

import logging

from fastapi.testclient import TestClient

from backend.main import app
from backend.masking import mask_chunks_with_stats
from backend.parser.docling_ingest import SAMPLE_RFP_PATH, ingest_document_with_metadata


def test_mask_chunks_with_stats_logs_redaction_counts(caplog) -> None:
    chunks, counts, warnings = ingest_document_with_metadata(SAMPLE_RFP_PATH)
    assert len(chunks) > 0
    assert warnings == []
    assert counts.get("client_terms", 0) >= 1
    assert counts.get("accounts", 0) >= 1
    assert counts.get("ifsc", 0) >= 1
    assert counts.get("emails", 0) >= 1
    assert counts.get("pricing_tables", 0) >= 1

    with caplog.at_level(logging.INFO, logger="backend.masking"):
        _, counts2 = mask_chunks_with_stats(chunks)
    assert counts2 == {}
    assert "PII scrubber processed" in caplog.text


def test_api_security_guards_headers_and_threads(monkeypatch) -> None:
    with TestClient(app) as client:
        # 1. Health reports kb_indexed & checkpoint_db_ok + security headers
        health = client.get("/api/health")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert isinstance(body["kb_indexed"], int) and body["kb_indexed"] > 0
        assert body["checkpoint_db_ok"] is True
        assert health.headers.get("x-content-type-options") == "nosniff"
        assert health.headers.get("x-frame-options") == "DENY"

        # 2. Path traversal / invalid thread_id rejected
        bad_tid = client.get("/api/rfp/state/bad$id")
        assert bad_tid.status_code == 400
        bad_tid_2 = client.get("/api/rfp/export/bad.thread/xlsx")
        assert bad_tid_2.status_code == 400

        # 3. Magic-byte header validation rejects spoofed PDF
        fake_pdf = client.post(
            "/api/rfp/run",
            files={"file": ("spoof.pdf", b"NOT_A_PDF_HEADER", "application/pdf")},
        )
        assert fake_pdf.status_code == 400
        assert "Invalid PDF" in fake_pdf.json()["detail"]

        # 4. Oversized upload rejected with 413
        monkeypatch.setenv("MAX_UPLOAD_MB", "1")
        big_md = b"# Big RFP\n" + (b"A" * (1024 * 1024 + 64))
        too_big = client.post(
            "/api/rfp/run",
            files={"file": ("big.md", big_md, "text/markdown")},
        )
        assert too_big.status_code == 413

        # 5. Optional API_AUTH_TOKEN enforcement when configured
        monkeypatch.setenv("API_AUTH_TOKEN", "secret-bidops-token")
        unauth = client.get("/api/rfp/threads")
        assert unauth.status_code == 401
        authed = client.get(
            "/api/rfp/threads",
            headers={"Authorization": "Bearer secret-bidops-token"},
        )
        assert authed.status_code == 200
        assert "threads" in authed.json()
        monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
