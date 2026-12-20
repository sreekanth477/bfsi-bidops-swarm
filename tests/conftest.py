"""Shared pytest fixtures and offline environment defaults for BFSI BidOps Swarm."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.graph.state import (
    BidOpsState,
    Citation,
    Epic,
    FitGapItem,
    FitScore,
    KBChunk,
    RequirementItem,
    RfpChunk,
    RiskItem,
    SafePlan,
    Severity,
    UserStory,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _isolated_bidops_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Force deterministic offline execution and isolated temp storage for every test."""
    checkpoint_dir = tmp_path / "checkpoints"
    output_dir = tmp_path / "output"
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("MOCK_LLM", "true")
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "false")
    monkeypatch.setenv("EMBEDDINGS", "hash")
    monkeypatch.setenv("KB_CLIENT", "inprocess")
    monkeypatch.setenv("QDRANT_PATH", ":memory:")
    monkeypatch.setenv("CHECKPOINT_DB", str(checkpoint_dir / "bidops.sqlite"))
    monkeypatch.setenv("OUTPUT_DIR", str(output_dir))
    monkeypatch.setenv("KB_DIR", str(REPO_ROOT / "knowledge_base"))
    monkeypatch.setenv("COLLECTION_NAME", "bfsi_reference_arch")
    monkeypatch.setenv("CLIENT_TERMS", "")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


@pytest.fixture()
def sample_state() -> BidOpsState:
    """Rich, fully grounded BidOpsState with 4 requirements (TF-001..TF-004)."""
    chunks = [
        RfpChunk(
            chunk_id="rfp-chk-1",
            text="TF-001: Import and Export Letter of Credit issuance and amendment workflow under UCP 600.",
            page_ref="1",
            section="Trade Finance Core",
            is_table=True,
            table_rows=[
                {
                    "Req ID": "TF-001",
                    "Category": "Trade Finance",
                    "Mandatory": "Yes",
                    "Requirement": "End-to-end Import/Export LC lifecycle with SWIFT MT700/MT707.",
                    "Page": "1",
                }
            ],
        ),
        RfpChunk(
            chunk_id="rfp-chk-2",
            text="TF-002: Cross-border payment settlement translation from MT103 to ISO 20022 pacs.008.",
            page_ref="2",
            section="Payments Standards",
            is_table=True,
            table_rows=[
                {
                    "Req ID": "TF-002",
                    "Category": "Payments Standards",
                    "Mandatory": "Yes",
                    "Requirement": "Support CBPR+ coexistence and MT103 to pacs.008 translation.",
                    "Page": "2",
                }
            ],
        ),
        RfpChunk(
            chunk_id="rfp-chk-3",
            text="TF-003: Automated RBI EDPMS and IDPMS regulatory reporting with payment data localization in India.",
            page_ref="3",
            section="Regulatory Compliance",
            is_table=True,
            table_rows=[
                {
                    "Req ID": "TF-003",
                    "Category": "Regulatory",
                    "Mandatory": "Yes",
                    "Requirement": "Automated bidirectional RBI EDPMS/IDPMS reporting and in-country data residency.",
                    "Page": "3",
                }
            ],
        ),
        RfpChunk(
            chunk_id="rfp-chk-4",
            text="TF-004: Real-time mainframe VSAM trade sub-ledger synchronization over proprietary SNA bridge.",
            page_ref="4",
            section="Legacy Integration",
            is_table=True,
            table_rows=[
                {
                    "Req ID": "TF-004",
                    "Category": "Legacy Integration",
                    "Mandatory": "No",
                    "Requirement": "Synchronous two-phase commit bridge to mainframe VSAM trade ledger.",
                    "Page": "4",
                }
            ],
        ),
    ]

    requirements = [
        RequirementItem(
            req_id="TF-001",
            category="Trade Finance",
            mandatory=True,
            summary="End-to-end Import and Export LC issuance, advising, and amendment workflow (SWIFT MT700/707).",
            page_ref="1",
        ),
        RequirementItem(
            req_id="TF-002",
            category="Payments Standards",
            mandatory=True,
            summary="ISO 20022 CBPR+ coexistence with MT103 to pacs.008 and MT940 to camt.053 translation.",
            page_ref="2",
        ),
        RequirementItem(
            req_id="TF-003",
            category="Regulatory",
            mandatory=True,
            summary="Bidirectional RBI EDPMS/IDPMS reporting and India payment data localization compliance.",
            page_ref="3",
        ),
        RequirementItem(
            req_id="TF-004",
            category="Legacy Integration",
            mandatory=False,
            summary="Synchronous two-phase commit adapter to legacy mainframe VSAM trade sub-ledger.",
            page_ref="4",
        ),
    ]

    kb_evidence = {
        "kb-trade-001": KBChunk(
            chunk_id="kb-trade-001",
            source="cots_trade_finance_matrix.md",
            domain="trade_finance",
            section="LC Lifecycle & SWIFT MT7xx",
            text=(
                "Finastra Trade Innovation, Temenos Transact Trade, and Finacle Trade Finance "
                "support Import/Export LC issuance and MT700/MT707 out-of-box (indicative, verify with vendor)."
            ),
            score=0.91,
        ),
        "kb-iso-001": KBChunk(
            chunk_id="kb-iso-001",
            source="iso20022_swift_standards.md",
            domain="payments_standards",
            section="CBPR+ MT to MX Coexistence",
            text=(
                "SWIFT CBPR+ maps MT103 single customer credit transfers to pacs.008 and MT940 statements "
                "to camt.053 via configurable translation rules."
            ),
            score=0.89,
        ),
        "kb-rbi-001": KBChunk(
            chunk_id="kb-rbi-001",
            source="rbi_kyc_aml_controls.md",
            domain="regulatory",
            section="RBI Data Localization & Trade Reporting",
            text=(
                "RBI 2018 Payment System Data Localization circular mandates full storage within India; "
                "EDPMS/IDPMS reporting typically requires country-specific custom adapter integration."
            ),
            score=0.87,
        ),
    }

    c1 = Citation(req_id="TF-001", page_ref="1")
    c2 = Citation(req_id="TF-002", page_ref="2")
    c3 = Citation(req_id="TF-003", page_ref="3")
    c4 = Citation(req_id="TF-004", page_ref="4")

    fit_gap = [
        FitGapItem(
            citation=c1,
            score=FitScore.OUT_OF_BOX,
            confidence=0.90,
            vendor_notes={
                "Finastra": "Native LC lifecycle and MT700/707 support in Trade Innovation.",
                "Temenos": "Standard LC module in Transact Trade.",
            },
            reference_chunk_ids=["kb-trade-001"],
            rationale="Standard UCP 600 LC workflow and SWIFT Category 7 messages are supported natively.",
            architect_notes="Validated standard LC parameter templates.",
        ),
        FitGapItem(
            citation=c2,
            score=FitScore.CONFIG,
            confidence=0.84,
            vendor_notes={
                "Finastra": "Configure ISO 20022 pacs.008/camt.053 mapping rules.",
                "AWS": "API Gateway schema validation for MX payloads.",
            },
            reference_chunk_ids=["kb-iso-001"],
            rationale="CBPR+ MT103->pacs.008 and MT940->camt.053 mappings require rule configuration.",
            architect_notes="",
        ),
        FitGapItem(
            citation=c3,
            score=FitScore.CUSTOM_BUILD,
            confidence=0.81,
            vendor_notes={
                "Finacle": "Requires custom India EDPMS/IDPMS SFTP/XML adapter and local region deployment.",
                "AWS": "Deploy in ap-south-1 (Mumbai) with KMS customer-managed keys.",
            },
            reference_chunk_ids=["kb-trade-001", "kb-rbi-001"],
            rationale="Country-specific RBI EDPMS/IDPMS integration and strict data residency require custom build.",
            architect_notes="Approved custom EDPMS microservice with 2-sprint compliance UAT buffer.",
            human_edited=True,
        ),
        FitGapItem(
            citation=c4,
            score=FitScore.NEEDS_SME,
            confidence=0.20,
            vendor_notes={},
            reference_chunk_ids=[],
            rationale="No KB evidence covers proprietary SNA VSAM two-phase commit bridge; Needs SME Verification.",
            architect_notes="Escalate to mainframe integration SME.",
        ),
    ]

    safe_plan = SafePlan(
        mermaid=(
            "flowchart LR\n"
            "  Core[\"Trade Finance Core\"] --> MX[\"ISO 20022 pacs.008 Translator\"]\n"
            "  Core --> EDPMS[\"RBI EDPMS/IDPMS Adapter\"]\n"
            "  Core --> Mainframe[\"Mainframe VSAM Spike\"]"
        ),
        epics=[
            Epic(
                epic_id="EPIC-01",
                title="Core LC Issuance & ISO 20022 Coexistence",
                pi=1,
                citations=[c1, c2],
                stories=[
                    UserStory(
                        story_id="US-101",
                        title="Configure Import/Export LC issuance and MT700 generation",
                        story_points=13,
                        citations=[c1],
                    ),
                    UserStory(
                        story_id="US-102",
                        title="Configure MT103 to pacs.008 and MT940 to camt.053 coexistence",
                        story_points=21,
                        citations=[c2],
                    ),
                ],
            ),
            Epic(
                epic_id="EPIC-02",
                title="RBI Regulatory Adapter, Legacy Discovery & UAT Cutover",
                pi=2,
                citations=[c3, c4],
                stories=[
                    UserStory(
                        story_id="US-201",
                        title="Build EDPMS/IDPMS reporting microservice in India region",
                        story_points=34,
                        citations=[c3],
                    ),
                    UserStory(
                        story_id="US-202",
                        title="Execute mainframe VSAM architectural spike and UAT dress rehearsal",
                        story_points=13,
                        citations=[c3, c4],
                    ),
                ],
            ),
        ],
        total_story_points=81,
        estimated_sprints=5,
        assumptions=[
            "All payment and trade data resides exclusively in AWS ap-south-1 (Mumbai) per RBI mandate.",
            "Bank provides RBI EDPMS sandbox schemas prior to PI 2 Sprint 1.",
            "Includes dedicated UAT wave, cutover dress rehearsal, and compliance sign-off buffer.",
        ],
    )

    risks = [
        RiskItem(
            risk_id="RISK-01",
            severity=Severity.HIGH,
            category="Regulatory Compliance",
            description="RBI EDPMS/IDPMS schema rejections or cross-border telemetry leak outside India region.",
            mitigation="Enforce VPC endpoint restrictions in ap-south-1 and run automated XSD validation in UAT.",
            citations=[c3],
        ),
        RiskItem(
            risk_id="RISK-02",
            severity=Severity.MEDIUM,
            category="Legacy Integration",
            description="Unverified SNA VSAM latency could impact end-of-day trade sub-ledger reconciliation.",
            mitigation="Run PI 1 mainframe SME discovery spike and decouple via asynchronous MQ if SLA permits.",
            citations=[c4],
        ),
    ]

    return BidOpsState(
        thread_id="test-thread-001",
        rfp_name="sample_rfp_trade_modernization.md",
        chunks=chunks,
        requirements=requirements,
        fit_gap=fit_gap,
        kb_evidence=kb_evidence,
        safe_plan=safe_plan,
        risks=risks,
        revision_count=1,
        max_revisions=1,
        traceability_flags=[],
        human_approved=True,
        approver="lead-architect",
    )
