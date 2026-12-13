"""Unit tests for PII/commercial scrubbing and LLM MaskedText runtime enforcement (Guardrail #3)."""

from __future__ import annotations

import pytest

from backend.graph.state import RequirementList, RfpChunk
from backend.masking import MaskedText, mask_chunks, scrub


def test_scrub_masks_pii_and_client_terms_case_insensitively() -> None:
    raw = (
        "RFP issued by Bharat Mercantile Bank (also referred to as bharat mercantile). "
        "Settlement Nostro Account: 1234567890123, IFSC BMBL0001234, Corporate PAN ABCDE1234F. "
        "Contact procurement@bharatmercantile.co.in or +91-9876543210 for queries. "
        "Technical scope covers TF-001, ISO 20022 pacs.008 translation, DR target RPO 15 minutes on page 3."
    )

    masked = scrub(raw, client_terms=["Bharat Mercantile Bank", "Bharat Mercantile"])

    assert isinstance(masked, MaskedText)
    assert isinstance(masked, str)

    lowered = masked.lower()
    assert "bharat mercantile" not in lowered
    assert "1234567890123" not in masked
    assert "BMBL0001234" not in masked
    assert "ABCDE1234F" not in masked
    assert "procurement@bharatmercantile.co.in" not in lowered
    assert "9876543210" not in masked

    assert "[CLIENT]" in masked
    assert "[IFSC]" in masked
    assert "[PAN]" in masked
    assert "[EMAIL]" in masked
    assert "[PHONE]" in masked
    assert "[ACCOUNT]" in masked

    # Domain identifiers and non-PII numbers must remain intact
    assert "TF-001" in masked
    assert "pacs.008" in masked
    assert "RPO 15 minutes" in masked
    assert "page 3" in masked


def test_mask_chunks_redacts_commercial_pricing_tables() -> None:
    req_chunk = RfpChunk(
        chunk_id="chk-req",
        text="| Req ID | Requirement |\n| TF-001 | LC issuance for Bharat Mercantile |",
        page_ref="2",
        section="Functional Requirements",
        is_table=True,
        table_rows=[
            {"Req ID": "TF-001", "Requirement": "LC issuance for Bharat Mercantile"}
        ],
    )
    pricing_chunk = RfpChunk(
        chunk_id="chk-price",
        text=(
            "| Line Item | Unit Price (INR) | 5-Year Commercial Total (INR) |\n"
            "| Core Trade License | 48,500,000 | 112,750,000 |"
        ),
        page_ref="6",
        section="Commercial Pricing Schedule",
        is_table=True,
        table_rows=[
            {
                "Line Item": "Core Trade License",
                "Unit Price (INR)": "48,500,000",
                "5-Year Commercial Total (INR)": "112,750,000",
            }
        ],
    )

    masked_chunks = mask_chunks([req_chunk, pricing_chunk], client_terms=["Bharat Mercantile"])
    assert len(masked_chunks) == 2

    masked_req, masked_price = masked_chunks
    assert "TF-001" in masked_req.text
    assert "bharat mercantile" not in masked_req.model_dump_json().lower()

    assert "[PRICING TABLE REDACTED]" in masked_price.text
    serialized_pricing = masked_price.model_dump_json()
    assert "48,500,000" not in serialized_pricing
    assert "112,750,000" not in serialized_pricing


def test_llm_router_rejects_raw_unmasked_str() -> None:
    from backend.llm import get_llm

    router = get_llm()
    raw_prompt = "Extract requirements for TF-001 from page 1."
    assert not isinstance(raw_prompt, MaskedText)

    with pytest.raises(TypeError):
        router.generate(
            "fast",
            raw_prompt,  # type: ignore[arg-type]
            RequirementList,
            task="rfp_decomposer",
        )
