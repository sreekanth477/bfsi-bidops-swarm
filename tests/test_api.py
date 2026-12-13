"""FastAPI TestClient lifecycle test covering run, state polling, 409 gate, SSE replay, approve, and export."""

from __future__ import annotations

import io
import json
import time

import openpyxl
from docx import Document
from fastapi.testclient import TestClient

from backend.graph.state import StepEvent
from backend.graph.workflow import NODE_ORDER
from backend.main import app


def _parse_sse_step_events(raw_body: str) -> list[StepEvent]:
    """Parse SSE text stream into validated StepEvent objects."""
    events: list[StepEvent] = []
    current_event_type: str | None = None
    data_lines: list[str] = []

    for line in raw_body.splitlines():
        if not line.strip():
            if data_lines and (current_event_type in (None, "step")):
                payload = "\n".join(data_lines)
                events.append(StepEvent.model_validate_json(payload))
            current_event_type = None
            data_lines = []
            continue

        if line.startswith("event:"):
            current_event_type = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data_lines.append(line[len("data:") :].strip())

    if data_lines and (current_event_type in (None, "step")):
        events.append(StepEvent.model_validate_json("\n".join(data_lines)))

    return events


def test_fastapi_full_hitl_lifecycle() -> None:
    with TestClient(app) as client:
        # 1. Health check
        health = client.get("/api/health")
        assert health.status_code == 200
        health_body = health.json()
        assert health_body.get("status") == "ok"
        assert health_body.get("mock_llm") is True

        # Unknown thread export -> 404
        missing = client.get("/api/rfp/export/unknown-thread-999/xlsx")
        assert missing.status_code == 404

        # 2. Trigger sample RFP run
        run_resp = client.post("/api/rfp/run", json={"sample": True})
        assert run_resp.status_code == 200
        thread_id = run_resp.json()["thread_id"]
        assert isinstance(thread_id, str) and len(thread_id) > 0

        # 3. Poll state until graph pauses at HITL checkpoint (awaiting_approval)
        deadline = time.monotonic() + 45.0
        state_payload = None
        while time.monotonic() < deadline:
            st_resp = client.get(f"/api/rfp/state/{thread_id}")
            assert st_resp.status_code == 200
            body = st_resp.json()
            if body["status"] == "awaiting_approval":
                state_payload = body
                break
            assert body["status"] != "error", f"Background graph run failed: {body}"
            time.sleep(0.05)

        assert state_payload is not None, "Timed out waiting for graph to reach awaiting_approval"
        assert state_payload["next"] == ["human_review"]
        assert len(state_payload["state"]["requirements"]) == 15
        assert len(state_payload["state"]["fit_gap"]) == 15

        # 4. Guardrail #4: exporting before human approval must return 409 Conflict
        pre_xlsx = client.get(f"/api/rfp/export/{thread_id}/xlsx")
        assert pre_xlsx.status_code == 409
        pre_docx = client.get(f"/api/rfp/export/{thread_id}/docx")
        assert pre_docx.status_code == 409

        # 5. SSE stream replays step history and closes on `interrupted`
        with client.stream("GET", f"/api/rfp/stream/{thread_id}") as stream_resp:
            assert stream_resp.status_code == 200
            sse_text = "".join(stream_resp.iter_text())

        events = _parse_sse_step_events(sse_text)
        assert events, f"Expected replayed StepEvents from SSE stream, got raw:\n{sse_text}"
        seen_nodes = {e.node for e in events}
        for agent_node in NODE_ORDER:
            assert agent_node in seen_nodes, f"Expected {agent_node} in SSE replay, got {seen_nodes}"
        assert events[-1].status == "interrupted"

        # 6. Approve with a Fit-Gap architect override
        approve_body = {
            "fit_gap": [
                {
                    "req_id": "TF-002",
                    "score": "Custom Build",
                    "architect_notes": "Architect override: custom ISO 20022 MX router",
                }
            ],
            "approver": "principal-architect",
        }
        approve_resp = client.post(
            f"/api/rfp/approve/{thread_id}",
            content=json.dumps(approve_body),
            headers={"Content-Type": "application/json"},
        )
        assert approve_resp.status_code == 200
        exports_info = approve_resp.json()["exports"]
        assert "xlsx" in exports_info and "docx" in exports_info

        # 7. Download both deliverables and verify valid binary Office payloads
        xlsx_resp = client.get(f"/api/rfp/export/{thread_id}/xlsx")
        assert xlsx_resp.status_code == 200
        assert xlsx_resp.content[:4] == b"PK\x03\x04"
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content))
        assert "RTM" in wb.sheetnames

        docx_resp = client.get(f"/api/rfp/export/{thread_id}/docx")
        assert docx_resp.status_code == 200
        assert docx_resp.content[:4] == b"PK\x03\x04"
        doc = Document(io.BytesIO(docx_resp.content))
        assert len(doc.paragraphs) > 0
