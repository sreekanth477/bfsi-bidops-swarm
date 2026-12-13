"""Tests for Docling RFP ingestion, table preservation, page references, and PII/pricing redaction."""

from __future__ import annotations

import json
import re
from pathlib import Path

from docx import Document

from backend.parser.docling_ingest import SAMPLE_RFP_PATH, ingest_document

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
REQ_ID_RE = re.compile(r"\bTF-\d{3}\b")


def _extract_pricing_numbers_from_raw_md(raw_text: str) -> list[str]:
    """Extract multi-digit formatted currency amounts from any pricing/commercial section in raw MD."""
    in_pricing = False
    numbers: list[str] = []
    for line in raw_text.splitlines():
        if line.lstrip().startswith("#"):
            in_pricing = any(
                kw in line.lower() for kw in ("pricing", "commercial", "fee schedule", "cost")
            )
            continue
        if in_pricing and "|" in line:
            numbers.extend(re.findall(r"\b\d{1,3}(?:,\d{2,3})+\b", line))
            numbers.extend(re.findall(r"\b\d{5,}\b", line))
    return list(dict.fromkeys(numbers))


def test_ingest_sample_rfp_extracts_all_15_requirements_and_scrubs_pii() -> None:
    assert SAMPLE_RFP_PATH.is_file(), f"Sample RFP missing at {SAMPLE_RFP_PATH}"
    raw_sample = SAMPLE_RFP_PATH.read_text(encoding="utf-8")

    chunks = ingest_document(SAMPLE_RFP_PATH)
    assert chunks, "Expected non-empty RfpChunk list from SAMPLE_RFP_PATH"
    assert all(c.page_ref and c.page_ref.strip() for c in chunks)

    table_chunks = [c for c in chunks if c.is_table]
    assert table_chunks, "Expected at least one table chunk from SAMPLE_RFP_PATH"

    found_req_ids: set[str] = set()
    req_page_refs: dict[str, str] = {}
    for chunk in table_chunks:
        for match in REQ_ID_RE.findall(chunk.text):
            found_req_ids.add(match)
            req_page_refs.setdefault(match, chunk.page_ref)
        for row in chunk.table_rows or []:
            row_blob = " ".join(str(v) for v in row.values())
            page_val = (
                row.get("Page")
                or row.get("page")
                or row.get("Page Ref")
                or chunk.page_ref
            )
            for match in REQ_ID_RE.findall(row_blob):
                found_req_ids.add(match)
                req_page_refs[match] = str(page_val).strip()

    expected_ids = {f"TF-{i:03d}" for i in range(1, 16)}
    assert expected_ids <= found_req_ids, f"Missing requirement IDs: {expected_ids - found_req_ids}"
    for req_id in expected_ids:
        assert req_page_refs.get(req_id), f"Missing page_ref for {req_id}"

    # Guardrail #3: verify PII, client name, and commercial pricing figures are scrubbed
    serialized = json.dumps([c.model_dump() for c in chunks])
    assert "bharat mercantile" not in serialized.lower()
    assert "1234567890123" not in serialized
    assert "BMBL0001234" not in serialized

    raw_emails = EMAIL_RE.findall(raw_sample)
    assert raw_emails, "Expected sample RFP fixture to contain a test email for scrubbing verification"
    for email in raw_emails:
        assert email.lower() not in serialized.lower()
    assert EMAIL_RE.findall(serialized) == []

    raw_pricing_numbers = _extract_pricing_numbers_from_raw_md(raw_sample)
    assert raw_pricing_numbers, "Expected pricing numbers in sample RFP Commercial table"
    assert any("[PRICING TABLE REDACTED]" in c.text for c in chunks)
    for num in raw_pricing_numbers:
        assert num not in serialized, f"Raw pricing number {num!r} leaked into ingested chunks"


def test_ingest_synthetic_docx_with_merged_header_table(tmp_path: Path) -> None:
    docx_path = tmp_path / "synthetic_merged_rfp.docx"

    doc = Document()
    doc.add_heading("1. Trade Finance Functional Requirements", level=1)
    doc.add_paragraph(
        "Confidential RFP prepared by Zenith Mercantile Bank for trade modernization."
    )

    table = doc.add_table(rows=5, cols=4)
    # Row 0: merged group headers
    hdr_left = table.cell(0, 0).merge(table.cell(0, 1))
    hdr_left.text = "Requirement Identifier"
    hdr_right = table.cell(0, 2).merge(table.cell(0, 3))
    hdr_right.text = "Functional Specification"

    # Row 1: column headers
    col_names = ["Req ID", "Category", "Mandatory", "Requirement"]
    for idx, col in enumerate(col_names):
        table.cell(1, idx).text = col

    # Rows 2..4: 3 requirement rows
    sample_rows = [
        ("TF-101", "Trade Finance", "Yes", "Import LC issuance and SWIFT MT700 dispatch"),
        ("TF-102", "Payments Standards", "Yes", "ISO 20022 pacs.008 outbound credit transfer"),
        ("TF-103", "Regulatory", "No", "Automated RBI EDPMS exception reconciliation"),
    ]
    for offset, row_vals in enumerate(sample_rows, start=2):
        for col_idx, val in enumerate(row_vals):
            table.cell(offset, col_idx).text = val

    doc.save(str(docx_path))

    chunks = ingest_document(docx_path, client_terms=["Zenith Mercantile Bank"])
    assert chunks, "Expected non-empty chunks from synthetic .docx"
    assert all(c.page_ref and c.page_ref.strip() for c in chunks)

    table_chunks = [c for c in chunks if c.is_table]
    assert table_chunks, "Expected Docling to extract a table chunk from synthetic .docx"

    combined_table_blob = json.dumps([c.model_dump() for c in table_chunks])
    for req_id in ("TF-101", "TF-102", "TF-103"):
        assert req_id in combined_table_blob, f"Expected {req_id} in parsed DOCX table chunks"

    assert any(c.table_rows and len(c.table_rows) >= 3 for c in table_chunks)

    full_serialized = json.dumps([c.model_dump() for c in chunks]).lower()
    assert "zenith mercantile bank" not in full_serialized
