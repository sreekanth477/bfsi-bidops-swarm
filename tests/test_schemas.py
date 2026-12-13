"""Unit tests for Pydantic v2 contracts and guardrail validators in backend.graph.state."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.graph.state import (
    BidOpsState,
    Citation,
    Epic,
    FitGapItem,
    FitScore,
    RiskItem,
    Severity,
    UserStory,
)


@pytest.mark.parametrize("valid_req_id", ["TF-01", "TF-001", "KYC-1024", "SWIFT-99", "AB-1234"])
def test_citation_accepts_valid_req_ids(valid_req_id: str) -> None:
    c = Citation(req_id=valid_req_id, page_ref="3")
    assert c.req_id == valid_req_id
    assert c.page_ref == "3"


@pytest.mark.parametrize(
    "invalid_req_id",
    ["", "tf-001", "A-001", "ABCDEF-001", "TF-1", "TF-12345", "TF001", "TF_001", "12-001"],
)
def test_citation_rejects_invalid_req_ids(invalid_req_id: str) -> None:
    with pytest.raises(ValidationError):
        Citation(req_id=invalid_req_id, page_ref="1")


def test_citation_requires_non_empty_page_ref() -> None:
    with pytest.raises(ValidationError):
        Citation(req_id="TF-001", page_ref="")


def test_fit_score_enum_values_exact() -> None:
    assert {s.value for s in FitScore} == {
        "Out-of-Box",
        "Config",
        "Custom Build",
        "Needs SME",
    }


@pytest.mark.parametrize(
    "non_sme_score",
    [FitScore.OUT_OF_BOX, FitScore.CONFIG, FitScore.CUSTOM_BUILD],
)
def test_fit_gap_non_sme_requires_reference_chunk_ids(non_sme_score: FitScore) -> None:
    citation = Citation(req_id="TF-001", page_ref="1")
    with pytest.raises(ValidationError):
        FitGapItem(
            citation=citation,
            score=non_sme_score,
            confidence=0.85,
            reference_chunk_ids=[],
            rationale="Claim without KB evidence must be rejected (Guardrail #2).",
        )

    grounded = FitGapItem(
        citation=citation,
        score=non_sme_score,
        confidence=0.85,
        reference_chunk_ids=["kb-chunk-01"],
        rationale="Grounded claim referencing retrieved KB chunk.",
    )
    assert grounded.reference_chunk_ids == ["kb-chunk-01"]


def test_fit_gap_needs_sme_succeeds_without_reference_chunk_ids() -> None:
    item = FitGapItem(
        citation=Citation(req_id="TF-004", page_ref="4"),
        score=FitScore.NEEDS_SME,
        confidence=0.2,
        reference_chunk_ids=[],
        rationale="No matching KB evidence; flagged for SME verification.",
    )
    assert item.score is FitScore.NEEDS_SME
    assert item.reference_chunk_ids == []


@pytest.mark.parametrize("bad_confidence", [-0.01, -1.0, 1.01, 2.5])
def test_fit_gap_confidence_bounds_rejected(bad_confidence: float) -> None:
    with pytest.raises(ValidationError):
        FitGapItem(
            citation=Citation(req_id="TF-001", page_ref="1"),
            score=FitScore.NEEDS_SME,
            confidence=bad_confidence,
            rationale="Bounds check.",
        )


@pytest.mark.parametrize("good_confidence", [0.0, 0.5, 1.0])
def test_fit_gap_confidence_bounds_accepted(good_confidence: float) -> None:
    item = FitGapItem(
        citation=Citation(req_id="TF-001", page_ref="1"),
        score=FitScore.NEEDS_SME,
        confidence=good_confidence,
        rationale="Bounds check.",
    )
    assert item.confidence == good_confidence


def test_epic_and_risk_item_require_at_least_one_citation() -> None:
    citation = Citation(req_id="TF-001", page_ref="1")

    with pytest.raises(ValidationError):
        Epic(epic_id="EPIC-01", title="Uncited Epic", pi=1, citations=[])

    with pytest.raises(ValidationError):
        UserStory(story_id="US-01", title="Uncited Story", story_points=5, citations=[])

    with pytest.raises(ValidationError):
        RiskItem(
            risk_id="RISK-01",
            severity=Severity.HIGH,
            category="Compliance",
            description="Uncited risk",
            mitigation="Mitigate",
            citations=[],
        )

    epic = Epic(
        epic_id="EPIC-01",
        title="Cited Epic",
        pi=1,
        citations=[citation],
        stories=[
            UserStory(story_id="US-01", title="Story 1", story_points=8, citations=[citation]),
            UserStory(story_id="US-02", title="Story 2", story_points=5, citations=[citation]),
        ],
    )
    assert epic.story_points == 13

    risk = RiskItem(
        risk_id="RISK-01",
        severity=Severity.HIGH,
        category="Compliance",
        description="Cited risk",
        mitigation="Mitigate",
        citations=[citation],
    )
    assert risk.citations == [citation]


def test_bidops_state_json_round_trip_and_critical_risk(sample_state: BidOpsState) -> None:
    raw_json = sample_state.model_dump_json()
    restored = BidOpsState.model_validate_json(raw_json)
    assert restored == sample_state
    assert set(restored.requirement_index().keys()) == {"TF-001", "TF-002", "TF-003", "TF-004"}

    assert restored.has_critical_risk() is False

    with_critical = restored.model_copy(
        update={
            "risks": [
                *restored.risks,
                RiskItem(
                    risk_id="RISK-CRIT",
                    severity=Severity.CRITICAL,
                    category="Data Residency",
                    description="Missing RBI data localization control.",
                    mitigation="Pin workloads to ap-south-1.",
                    citations=[Citation(req_id="TF-003", page_ref="3")],
                ),
            ]
        }
    )
    assert with_critical.has_critical_risk() is True
