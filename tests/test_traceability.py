"""Unit tests for requirement citation and KB evidence traceability checks (Guardrail #1 & #2)."""

from __future__ import annotations

from backend.graph.state import BidOpsState, Citation
from backend.traceability import validate


def test_validate_passes_clean_grounded_state(sample_state: BidOpsState) -> None:
    assert validate(sample_state) == []


def test_validate_flags_unknown_req_id_in_fit_gap(sample_state: BidOpsState) -> None:
    bad_item = sample_state.fit_gap[0].model_copy(
        update={"citation": Citation(req_id="TF-999", page_ref="1")}
    )
    bad_state = sample_state.model_copy(
        update={"fit_gap": [bad_item, *sample_state.fit_gap[1:]]}
    )
    flags = validate(bad_state)
    assert flags, "Expected traceability flag for unknown req_id TF-999 in fit_gap"
    assert any("TF-999" in f for f in flags)


def test_validate_flags_mismatched_page_ref_in_fit_gap(sample_state: BidOpsState) -> None:
    bad_item = sample_state.fit_gap[0].model_copy(
        update={"citation": Citation(req_id="TF-001", page_ref="99")}
    )
    bad_state = sample_state.model_copy(
        update={"fit_gap": [bad_item, *sample_state.fit_gap[1:]]}
    )
    flags = validate(bad_state)
    assert flags, "Expected traceability flag for mismatched page_ref on TF-001 in fit_gap"
    assert any("TF-001" in f for f in flags)


def test_validate_flags_unknown_req_id_and_bad_page_in_epic(sample_state: BidOpsState) -> None:
    assert sample_state.safe_plan is not None
    bad_epic = sample_state.safe_plan.epics[0].model_copy(
        update={"citations": [Citation(req_id="TF-888", page_ref="1")]}
    )
    bad_plan = sample_state.safe_plan.model_copy(
        update={"epics": [bad_epic, *sample_state.safe_plan.epics[1:]]}
    )
    flags_unknown = validate(sample_state.model_copy(update={"safe_plan": bad_plan}))
    assert flags_unknown
    assert any("TF-888" in f for f in flags_unknown)

    bad_page_epic = sample_state.safe_plan.epics[0].model_copy(
        update={"citations": [Citation(req_id="TF-001", page_ref="42")]}
    )
    bad_page_plan = sample_state.safe_plan.model_copy(
        update={"epics": [bad_page_epic, *sample_state.safe_plan.epics[1:]]}
    )
    flags_page = validate(sample_state.model_copy(update={"safe_plan": bad_page_plan}))
    assert flags_page
    assert any("TF-001" in f for f in flags_page)


def test_validate_flags_unknown_req_id_and_bad_page_in_risk(sample_state: BidOpsState) -> None:
    bad_risk = sample_state.risks[0].model_copy(
        update={"citations": [Citation(req_id="TF-777", page_ref="3")]}
    )
    flags_unknown = validate(
        sample_state.model_copy(update={"risks": [bad_risk, *sample_state.risks[1:]]})
    )
    assert flags_unknown
    assert any("TF-777" in f for f in flags_unknown)

    bad_page_risk = sample_state.risks[0].model_copy(
        update={"citations": [Citation(req_id="TF-003", page_ref="88")]}
    )
    flags_page = validate(
        sample_state.model_copy(update={"risks": [bad_page_risk, *sample_state.risks[1:]]})
    )
    assert flags_page
    assert any("TF-003" in f for f in flags_page)


def test_validate_flags_unindexed_reference_chunk_id(sample_state: BidOpsState) -> None:
    bad_fg = sample_state.fit_gap[0].model_copy(
        update={"reference_chunk_ids": ["unindexed-ghost-chunk-id"]}
    )
    bad_state = sample_state.model_copy(
        update={"fit_gap": [bad_fg, *sample_state.fit_gap[1:]]}
    )
    flags = validate(bad_state)
    assert flags, "Expected traceability flag for unindexed reference_chunk_id"
    assert any("unindexed-ghost-chunk-id" in f for f in flags)
