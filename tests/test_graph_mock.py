"""End-to-end LangGraph mock execution: 1-revision cap, SqliteSaver restart persistence, and HITL resume."""

from __future__ import annotations

from pathlib import Path

from langgraph.types import Command

from backend.graph.state import (
    ApprovalPayload,
    BidOpsState,
    FitGapEdit,
    FitScore,
    StepEvent,
)
from backend.graph.workflow import build_graph, make_checkpointer
from backend.parser.docling_ingest import SAMPLE_RFP_PATH, ingest_document
from backend.traceability import validate


def test_langgraph_mock_hitl_revision_cap_and_sqlite_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "checkpoints" / "restart_test.sqlite"
    db_path.parent.mkdir(parents=True, exist_ok=True)

    chunks = ingest_document(SAMPLE_RFP_PATH)
    assert chunks

    thread_id = "thread-mock-e2e-001"
    cfg = {"configurable": {"thread_id": thread_id}}
    events: list[StepEvent] = []

    cp1 = make_checkpointer(db_path)
    graph1 = build_graph(checkpointer=cp1, event_sink=events.append)

    initial_state = BidOpsState(
        thread_id=thread_id,
        rfp_name=SAMPLE_RFP_PATH.name,
        chunks=chunks,
    )
    graph1.invoke(initial_state, cfg)

    snap1 = graph1.get_state(cfg)
    assert snap1.next == ("human_review",), f"Expected graph paused at human_review, got {snap1.next}"

    paused_state = BidOpsState.model_validate(snap1.values)
    assert len(paused_state.requirements) == 15
    assert len(paused_state.fit_gap) == 15

    # Every non-SME Fit-Gap item must be grounded in retrieved KB chunks
    for item in paused_state.fit_gap:
        if item.score is not FitScore.NEEDS_SME:
            assert item.reference_chunk_ids, f"{item.citation.req_id} missing reference_chunk_ids"
            assert set(item.reference_chunk_ids) <= set(paused_state.kb_evidence.keys())

    # Verify 1-revision loop triggered once and stopped (safe_architect x2, red_team_reviewer x2)
    safe_completed = [
        e for e in events if e.node == "safe_architect" and e.status == "completed"
    ]
    red_team_completed = [
        e for e in events if e.node == "red_team_reviewer" and e.status == "completed"
    ]
    assert len(safe_completed) == 2, f"Expected safe_architect to complete twice, got {len(safe_completed)}"
    assert len(red_team_completed) == 2, (
        f"Expected red_team_reviewer to complete twice, got {len(red_team_completed)}"
    )
    assert paused_state.revision_count == 1
    assert paused_state.traceability_flags == []
    assert validate(paused_state) == []
    assert paused_state.human_approved is False

    # Simulate backend process restart against the same SQLite checkpoint DB file
    conn1 = getattr(cp1, "conn", None)
    if conn1 is not None:
        conn1.close()

    cp2 = make_checkpointer(db_path)
    graph2 = build_graph(checkpointer=cp2)

    snap_after_restart = graph2.get_state(cfg)
    assert snap_after_restart.next == ("human_review",)

    resume_payload = ApprovalPayload(
        fit_gap=[
            FitGapEdit(
                req_id="TF-001",
                score=FitScore.CUSTOM_BUILD,
                architect_notes="Architect override for legacy adapter",
            )
        ]
    )
    graph2.invoke(Command(resume=resume_payload.model_dump()), cfg)

    snap_final = graph2.get_state(cfg)
    assert snap_final.next == ()

    final_state = BidOpsState.model_validate(snap_final.values)
    assert final_state.human_approved is True

    tf001 = next(item for item in final_state.fit_gap if item.citation.req_id == "TF-001")
    assert tf001.score is FitScore.CUSTOM_BUILD
    assert tf001.architect_notes == "Architect override for legacy adapter"

    assert "xlsx" in final_state.exports and "docx" in final_state.exports
    xlsx_path = Path(final_state.exports["xlsx"])
    docx_path = Path(final_state.exports["docx"])
    assert xlsx_path.is_file() and xlsx_path.stat().st_size > 0
    assert docx_path.is_file() and docx_path.stat().st_size > 0

    conn2 = getattr(cp2, "conn", None)
    if conn2 is not None:
        conn2.close()
