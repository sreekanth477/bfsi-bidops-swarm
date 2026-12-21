"""Tests for Priority 2: Node 0 Go/No-Go Bid Qualification & Pre-Bid Clarifications Exporter."""

from __future__ import annotations

import io
from pathlib import Path
import sqlite3
import time
from typing import Any

from fastapi.testclient import TestClient
import openpyxl
import pytest

from backend import traceability
from backend.exporters.clarifications_excel import CLARIFICATION_HEADERS, write_clarifications
from backend.graph.state import BidOpsState, StepEvent
from backend.graph.workflow import build_graph, make_checkpointer
from backend.history import RunIndex
from backend.kb_client import get_kb_client
from backend.llm import get_llm
from backend.main import SEEDED_DEMO_THREAD_ID, app
from backend.parser.docling_ingest import SAMPLE_RFP_PATH, ingest_document


def _wait_until_status(
    client: TestClient,
    thread_id: str,
    expected: set[str],
    timeout_s: float = 45.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/rfp/state/{thread_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in expected:
            return body
        assert body["status"] != "error", f"Thread '{thread_id}' errored: {body}"
        time.sleep(0.05)
    raise AssertionError(f"Timed out waiting for '{thread_id}' to reach {expected}")


def test_bid_qualifier_populates_grounded_gonogo_clarifications_and_fast_tokens(
    tmp_path: Path,
) -> None:
    """Verify Node 0 populates 5-axis Go/No-Go + grounded Q&A citations + fast-tier telemetry."""
    cp = make_checkpointer(tmp_path / "qual.sqlite")
    events: list[StepEvent] = []
    graph = build_graph(
        checkpointer=cp,
        kb_client=get_kb_client(),
        llm=get_llm(),
        event_sink=events.append,
    )

    chunks = ingest_document(SAMPLE_RFP_PATH)
    tid = "qual-sample-01"
    cfg = {"configurable": {"thread_id": tid}}
    graph.invoke(
        BidOpsState(thread_id=tid, rfp_name=SAMPLE_RFP_PATH.name, chunks=chunks),
        cfg,
    )

    snap = graph.get_state(cfg)
    assert tuple(snap.next) == ("human_review",)
    state = (
        snap.values
        if isinstance(snap.values, BidOpsState)
        else BidOpsState.model_validate(snap.values)
    )

    # 1. Go / No-Go assessment has 5 weighted axes summing to 1.0
    assert state.go_no_go is not None
    gng = state.go_no_go
    assert gng.decision in {"BID", "BID_WITH_PARTNER", "NO_BID"}
    assert len(gng.dimensions) == 5
    assert abs(sum(d.weight for d in gng.dimensions) - 1.0) < 1e-6
    expected_names = {
        "Domain Fit",
        "Regulatory Feasibility",
        "COTS Coverage",
        "Timeline Realism",
        "Delivery Risk",
    }
    assert {d.name for d in gng.dimensions} == expected_names

    req_map = state.requirement_index()
    for dim in gng.dimensions:
        assert dim.evidence_refs, f"Dimension '{dim.name}' missing evidence_refs"
        for ref_id in dim.evidence_refs:
            assert ref_id in req_map, f"Ungrounded evidence_ref '{ref_id}' in '{dim.name}'"

    # 2. Clarification questions (6-8) strictly cite parsed req_id + matching page_ref
    assert 6 <= len(state.clarification_questions) <= 8
    for cq in state.clarification_questions:
        assert cq.req_id in req_map
        assert cq.page_ref == req_map[cq.req_id].page_ref
        assert cq.priority in {"Blocker", "High", "Medium"}

    # 3. Fast-tier token usage incremented by both rfp_decomposer and bid_qualifier (>= 2 fast calls)
    fast_tier = (state.token_usage.get("by_tier") or {}).get("fast") or {}
    assert int(fast_tier.get("calls", 0)) >= 2
    assert int(fast_tier.get("prompt_tokens", 0)) > 0

    # 4. Zero traceability violations
    assert traceability.validate(state) == []

    # 5. Exporter rejects placeholder tokens if injected
    bad_q = state.clarification_questions[0].model_copy(
        update={"proposed_question": "Please confirm {{bank_placeholder}} SLA"}
    )
    bad_state = state.model_copy(
        update={"clarification_questions": [bad_q, *state.clarification_questions[1:]]}
    )
    with pytest.raises(ValueError, match="placeholder"):
        write_clarifications(bad_state, tmp_path / "bad_clarifications.xlsx")


def test_stop_on_no_bid_halts_before_fit_gap_with_zero_reasoning_calls(
    tmp_path: Path,
) -> None:
    """Verify `stop_on_no_bid=True` with a `NO_BID` assessment halts before `fit_gap_agent`."""
    no_bid_md = tmp_path / "unviable_rfp.md"
    no_bid_md.write_text(
        "<!-- page: 1 -->\n"
        "## Mandatory Scope\n\n"
        "| Req ID | Category | Mandatory | Requirement | Page |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| NB-001 | Custody | Y | Provide unlicensed crypto custody and offshore-only data residency prohibiting India (no_bid_trigger). | 1 |\n"
        "| NB-002 | Core | Y | Zero COTS allowed full mainframe assembler rewrite in 30 days. | 1 |\n",
        encoding="utf-8",
    )

    cp = make_checkpointer(tmp_path / "nobid.sqlite")
    events: list[StepEvent] = []
    graph = build_graph(
        checkpointer=cp,
        kb_client=get_kb_client(),
        llm=get_llm(),
        event_sink=events.append,
    )

    chunks = ingest_document(no_bid_md)
    tid = "nobid-halt-01"
    cfg = {"configurable": {"thread_id": tid}}
    graph.invoke(
        BidOpsState(
            thread_id=tid,
            rfp_name=no_bid_md.name,
            chunks=chunks,
            stop_on_no_bid=True,
        ),
        cfg,
    )

    snap = graph.get_state(cfg)
    # Graph terminated at END without entering fit_gap_agent or human_review
    assert tuple(snap.next) == ()
    state = (
        snap.values
        if isinstance(snap.values, BidOpsState)
        else BidOpsState.model_validate(snap.values)
    )

    assert state.go_no_go is not None
    assert state.go_no_go.decision == "NO_BID"
    assert len(state.go_no_go.mandatory_blockers) >= 1
    assert len(state.clarification_questions) >= 1

    # Downstream reasoning agents never ran -> zero Fit-Gap, SAFe, Red-Team, and zero reasoning calls
    assert state.fit_gap == []
    assert state.safe_plan is None
    assert state.risks == []
    by_tier = state.token_usage.get("by_tier") or {}
    assert "reasoning" not in by_tier
    assert int((by_tier.get("fast") or {}).get("calls", 0)) == 2

    executed_nodes = {e.node for e in events}
    assert executed_nodes == {"rfp_decomposer", "bid_qualifier"}
    assert any(e.status == "halted_no_bid" for e in events)
    assert traceability.validate(state) == []


def test_pre_hitl_clarifications_export_allowed_while_rtm_and_brief_remain_409() -> None:
    """Verify `clarifications` downloads at HITL pause while `xlsx` & `docx` enforce 409."""
    with TestClient(app) as client:
        run_resp = client.post("/api/rfp/run", json={"sample": True})
        assert run_resp.status_code == 200
        tid = run_resp.json()["thread_id"]

        state_body = _wait_until_status(client, tid, {"awaiting_approval"})
        assert state_body["state"]["human_approved"] is False
        assert state_body["state"]["go_no_go"] is not None

        # RTM (.xlsx) and Proposal Brief (.docx) remain strictly 409-gated prior to HITL approval
        assert client.get(f"/api/rfp/export/{tid}/xlsx").status_code == 409
        assert client.get(f"/api/rfp/export/{tid}/docx").status_code == 409

        # Pre-Bid Clarifications (.xlsx) is unlocked immediately while paused at human_review
        clar_resp = client.get(f"/api/rfp/export/{tid}/clarifications")
        assert clar_resp.status_code == 200
        assert clar_resp.content[:4] == b"PK\x03\x04"
        assert f"prebid_clarifications_{tid}.xlsx" in (
            clar_resp.headers.get("content-disposition") or ""
        )

        wb = openpyxl.load_workbook(io.BytesIO(clar_resp.content))
        assert "Pre-Bid Clarifications" in wb.sheetnames
        assert "Go-No-Go Scorecard" in wb.sheetnames

        ws = wb["Pre-Bid Clarifications"]
        assert ws.freeze_panes == "A8"
        header_vals = [ws.cell(row=7, column=c).value for c in range(1, 11)]
        assert header_vals == CLARIFICATION_HEADERS

        # Verify summary block + data rows + blank client response columns
        assert ws.cell(row=2, column=3).value == "sample_rfp_trade_modernization.md"
        first_q_id = ws.cell(row=8, column=1).value
        assert isinstance(first_q_id, str) and first_q_id.startswith("CQ-")
        assert ws.cell(row=8, column=9).value in ("", None)
        assert ws.cell(row=8, column=10).value in ("", None)


def test_sqlite_rfp_runs_alter_migration_threads_metadata_and_seeded_refresh(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify `ALTER TABLE` upgrade on legacy `rfp_runs` DB and `/api/rfp/threads` Go/No-Go fields."""
    legacy_db = tmp_path / "legacy_bidops.sqlite"
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE rfp_runs (
            thread_id           TEXT PRIMARY KEY,
            rfp_filename        TEXT NOT NULL,
            status              TEXT NOT NULL CHECK (status IN
                                    ('running','awaiting_approval','approved','exported','error')),
            requirement_count   INTEGER NOT NULL DEFAULT 0,
            critical_risk_count INTEGER NOT NULL DEFAULT 0,
            estimated_usd       REAL    NOT NULL DEFAULT 0.0,
            is_seeded_demo      INTEGER NOT NULL DEFAULT 0,
            owner_session       TEXT,
            created_at          TEXT NOT NULL,
            updated_at          TEXT NOT NULL
        );
        INSERT INTO rfp_runs VALUES (
            'legacy-thread-1', 'old_rfp.pdf', 'awaiting_approval',
            10, 1, 0.0, 0, NULL, '2026-12-01T00:00:00+00:00', '2026-12-01T00:00:00+00:00'
        );
        """
    )
    conn.commit()
    conn.close()

    # Opening RunIndex on legacy DB must migrate columns in-place without losing existing rows
    idx = RunIndex(legacy_db)
    try:
        legacy_row = idx.get("legacy-thread-1")
        assert legacy_row is not None
        assert legacy_row.rfp_filename == "old_rfp.pdf"
        assert legacy_row.go_no_go_decision is None
        assert legacy_row.clarification_count == 0
    finally:
        idx.close()

    # Start FastAPI in PUBLIC_DEMO_MODE against this upgraded DB and verify seeded demo metadata
    monkeypatch.setenv("CHECKPOINT_DB", str(legacy_db))
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "true")

    with TestClient(app) as client:
        threads = client.get("/api/rfp/threads").json()["threads"]
        seeded = next((t for t in threads if t["thread_id"] == SEEDED_DEMO_THREAD_ID), None)
        assert seeded is not None
        assert seeded["go_no_go_decision"] == "BID_WITH_PARTNER"
        assert seeded["clarification_count"] >= 6

        # Also verify API run with stop_on_no_bid=True exposes NO_BID in /api/rfp/threads
        unviable_bytes = (
            b"<!-- page: 1 -->\n## Scope\n\n"
            b"| Req ID | Category | Mandatory | Requirement | Page |\n"
            b"| --- | --- | --- | --- | --- |\n"
            b"| NB-010 | Policy | Y | Mandatory unlicensed crypto custody (no_bid_trigger). | 1 |\n"
        )
        nb_run = client.post(
            "/api/rfp/run",
            headers={"X-Demo-Session": "sess-nobid-test"},
            data={"stop_on_no_bid": "true"},
            files={"file": ("nobid_test.md", unviable_bytes, "text/markdown")},
        )
        assert nb_run.status_code == 200
        nb_tid = nb_run.json()["thread_id"]
        _wait_until_status(client, nb_tid, {"completed"})

        scoped_threads = client.get(
            "/api/rfp/threads",
            headers={"X-Demo-Session": "sess-nobid-test"},
        ).json()["threads"]
        nb_entry = next(t for t in scoped_threads if t["thread_id"] == nb_tid)
        assert nb_entry["go_no_go_decision"] == "NO_BID"
        assert nb_entry["clarification_count"] >= 1
        assert nb_entry["status"] == "exported"
