"""Tests for `rfp_runs` thread history index, lifecycle sync, and `PUBLIC_DEMO_MODE` guardrails."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from backend.graph.state import StepEvent
from backend.history import RunIndex
from backend.main import SEEDED_DEMO_THREAD_ID, app


def _wait_until_awaiting_approval(
    client: TestClient,
    thread_id: str,
    timeout_s: float = 45.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/rfp/state/{thread_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] == "awaiting_approval":
            return body
        assert body["status"] != "error", f"Run '{thread_id}' failed: {body}"
        time.sleep(0.05)
    raise AssertionError(f"Timed out waiting for '{thread_id}' to reach awaiting_approval")


def test_run_index_step_transitions_and_ordering(tmp_path: Path) -> None:
    """Verify exact status transitions (`running` -> `awaiting_approval` -> `approved` -> `exported` / `error`)."""
    db_file = tmp_path / "index_test.sqlite"
    idx = RunIndex(db_file)
    try:
        idx.upsert_start("tid-alpha", rfp_filename="alpha_rfp.md", status="running")
        row = idx.get("tid-alpha")
        assert row is not None and row.status == "running"

        # 1. HITL interrupt -> awaiting_approval
        idx.apply_step_event(
            StepEvent(
                thread_id="tid-alpha",
                node="human_review",
                status="interrupted",
                elapsed_ms=5,
                summary={"fit_gap": 15},
            )
        )
        row = idx.get("tid-alpha")
        assert row is not None and row.status == "awaiting_approval"

        # 2. Human review completed -> approved
        idx.apply_step_event(
            StepEvent(
                thread_id="tid-alpha",
                node="human_review",
                status="completed",
                elapsed_ms=12,
                summary={"approver": "architect"},
            )
        )
        row = idx.get("tid-alpha")
        assert row is not None and row.status == "approved"

        # 3. Deliverables written -> exported
        idx.apply_step_event(
            StepEvent(
                thread_id="tid-alpha",
                node="export",
                status="export_ready",
                elapsed_ms=20,
                summary={},
            )
        )
        row = idx.get("tid-alpha")
        assert row is not None and row.status == "exported"

        # 4. Second run started later appears first (`updated_at DESC`), and error transition works
        time.sleep(0.01)
        idx.upsert_start("tid-beta", rfp_filename="beta_rfp.pdf", status="running")
        recent = idx.list_recent()
        assert [r.thread_id for r in recent] == ["tid-beta", "tid-alpha"]

        idx.apply_step_event(
            StepEvent(
                thread_id="tid-beta",
                node="rfp_decomposer",
                status="error",
                elapsed_ms=3,
                summary={"error": "boom"},
            )
        )
        beta = idx.get("tid-beta")
        assert beta is not None and beta.status == "error"
    finally:
        idx.close()


def test_threads_endpoint_ordering_lifecycle_and_delete() -> None:
    """Verify `/api/rfp/threads` ordering, end-to-end lifecycle updates, and `DELETE` in private mode."""
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["status"] == "ok"
        assert health["public_demo_mode"] is False
        assert health["seeded_demo_thread_id"] is None
        assert health["mock_llm"] is True

        # Run 1 -> reaches awaiting_approval
        r1 = client.post("/api/rfp/run", json={"sample": True})
        assert r1.status_code == 200
        tid1 = r1.json()["thread_id"]
        _wait_until_awaiting_approval(client, tid1)

        threads_1 = client.get("/api/rfp/threads").json()["threads"]
        entry_1 = next(t for t in threads_1 if t["thread_id"] == tid1)
        assert entry_1["rfp_filename"] == "sample_rfp_trade_modernization.md"
        assert entry_1["status"] == "awaiting_approval"
        assert entry_1["requirement_count"] == 15
        assert entry_1["is_seeded_demo"] is False
        assert isinstance(entry_1["estimated_usd"], float)

        # Run 2 -> newer `updated_at`, so it appears before Run 1
        time.sleep(0.02)
        r2 = client.post("/api/rfp/run", json={"sample": True})
        assert r2.status_code == 200
        tid2 = r2.json()["thread_id"]
        _wait_until_awaiting_approval(client, tid2)

        threads_2 = client.get("/api/rfp/threads").json()["threads"]
        ids_2 = [t["thread_id"] for t in threads_2]
        assert ids_2.index(tid2) < ids_2.index(tid1)

        # Approving Run 1 advances status (`approved` -> `exported`) and bumps it above Run 2
        time.sleep(0.02)
        app_resp = client.post(
            f"/api/rfp/approve/{tid1}",
            json={"fit_gap": [], "approver": "chief-architect"},
        )
        assert app_resp.status_code == 200

        threads_3 = client.get("/api/rfp/threads").json()["threads"]
        ids_3 = [t["thread_id"] for t in threads_3]
        assert ids_3.index(tid1) < ids_3.index(tid2)
        updated_1 = next(t for t in threads_3 if t["thread_id"] == tid1)
        assert updated_1["status"] == "exported"

        # Deleting Run 2 in private mode succeeds and removes it from both index and state
        del_resp = client.delete(f"/api/rfp/threads/{tid2}")
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] == tid2

        after_del = [t["thread_id"] for t in client.get("/api/rfp/threads").json()["threads"]]
        assert tid2 not in after_del
        assert client.get(f"/api/rfp/state/{tid2}").status_code == 404


def test_public_demo_seeding_delete_protection_and_mock_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify startup seeding of `demo-trade-finance-v1`, 403 delete protection, forced mock, and CORS."""
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "true")
    monkeypatch.setenv("MOCK_LLM", "false")
    monkeypatch.setenv("ADMIN_API_KEY", "super-secret-admin-key")
    monkeypatch.setenv(
        "ALLOWED_ORIGINS",
        "https://bfsi-bidops-swarm-dev.vercel.app,https://smart-sree-solutions.lovable.app",
    )

    with TestClient(app) as client:
        # 1. Health reports public demo mode, seeded demo thread ID, and forced mock_llm for anonymous visitors
        h_anon = client.get("/api/health")
        assert h_anon.status_code == 200
        hb = h_anon.json()
        assert hb["public_demo_mode"] is True
        assert hb["seeded_demo_thread_id"] == SEEDED_DEMO_THREAD_ID
        assert hb["mock_llm"] is True

        # Admin key unlocks real LLM flag (`MOCK_LLM=false`)
        h_admin = client.get("/api/health", headers={"X-Admin-Key": "super-secret-admin-key"})
        assert h_admin.json()["mock_llm"] is False

        # 2. CORS honors ALLOWED_ORIGINS
        cors_resp = client.options(
            "/api/rfp/threads",
            headers={
                "Origin": "https://smart-sree-solutions.lovable.app",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert (
            cors_resp.headers.get("access-control-allow-origin")
            == "https://smart-sree-solutions.lovable.app"
        )

        # 3. Seeded demo thread is listed with `is_seeded_demo=True` and `awaiting_approval`
        threads = client.get("/api/rfp/threads").json()["threads"]
        seeded = next((t for t in threads if t["thread_id"] == SEEDED_DEMO_THREAD_ID), None)
        assert seeded is not None
        assert seeded["is_seeded_demo"] is True
        assert seeded["status"] == "awaiting_approval"
        assert seeded["requirement_count"] == 15
        assert seeded["estimated_usd"] == 0.0

        # 4. Deleting seeded demo (or any thread in PUBLIC_DEMO_MODE) returns 403
        del_seeded = client.delete(f"/api/rfp/threads/{SEEDED_DEMO_THREAD_ID}")
        assert del_seeded.status_code == 403

        # 5. Visitor session isolation + fork-on-approve keeps `demo-trade-finance-v1` pristine
        fork_approve = client.post(
            f"/api/rfp/approve/{SEEDED_DEMO_THREAD_ID}",
            headers={"X-Demo-Session": "sess-visitor-a"},
            json={
                "fit_gap": [
                    {
                        "req_id": "TF-002",
                        "score": "Custom Build",
                        "architect_notes": "Public demo visitor edit",
                    }
                ],
                "approver": "linkedin-visitor",
            },
        )
        assert fork_approve.status_code == 200
        fork_body = fork_approve.json()
        forked_tid = fork_body["thread_id"]
        assert forked_tid != SEEDED_DEMO_THREAD_ID
        assert fork_body["forked_from"] == SEEDED_DEMO_THREAD_ID

        # Original seeded demo remains untouched at `awaiting_approval`
        seeded_state = client.get(f"/api/rfp/state/{SEEDED_DEMO_THREAD_ID}").json()
        assert seeded_state["status"] == "awaiting_approval"
        assert seeded_state["state"]["human_approved"] is False

        # Visitor A sees seeded demo + forked copy; Visitor B only sees seeded demo
        vis_a_ids = [
            t["thread_id"]
            for t in client.get(
                "/api/rfp/threads", headers={"X-Demo-Session": "sess-visitor-a"}
            ).json()["threads"]
        ]
        assert SEEDED_DEMO_THREAD_ID in vis_a_ids and forked_tid in vis_a_ids

        vis_b_ids = [
            t["thread_id"]
            for t in client.get(
                "/api/rfp/threads", headers={"X-Demo-Session": "sess-visitor-b"}
            ).json()["threads"]
        ]
        assert vis_b_ids == [SEEDED_DEMO_THREAD_ID]

    # Even if PUBLIC_DEMO_MODE is later turned off on the same DB, `is_seeded_demo=True` remains 403-protected
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "false")
    with TestClient(app) as client2:
        still_protected = client2.delete(f"/api/rfp/threads/{SEEDED_DEMO_THREAD_ID}")
        assert still_protected.status_code == 403


def test_public_demo_rate_limit_429_and_upload_cap_413(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify 5 req/min per-IP rate limit (429) and 5 MB upload cap (413) in `PUBLIC_DEMO_MODE=true`."""
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "true")
    monkeypatch.setenv("MAX_UPLOAD_MB", "25")  # public demo must still cap at 5 MB
    monkeypatch.setenv("ADMIN_API_KEY", "admin-bypass-key")

    with TestClient(app) as client:
        # 1. File > 5 MB rejected with 413 in public demo mode
        oversized_md = b"# Trade RFP\n" + (b"X" * (5 * 1024 * 1024 + 1024))
        up_resp = client.post(
            "/api/rfp/run",
            headers={"X-Forwarded-For": "198.51.100.10"},
            files={"file": ("oversized_rfp.md", oversized_md, "text/markdown")},
        )
        assert up_resp.status_code == 413
        assert "5 MB" in up_resp.json()["detail"]

        # 2. Per-IP rate limit: 5 runs allowed, 6th rejected with 429
        ip_headers = {"X-Forwarded-For": "203.0.113.77"}
        started_ids: list[str] = []
        for _ in range(5):
            ok_resp = client.post("/api/rfp/run", json={"sample": True}, headers=ip_headers)
            assert ok_resp.status_code == 200
            started_ids.append(ok_resp.json()["thread_id"])

        sixth_resp = client.post("/api/rfp/run", json={"sample": True}, headers=ip_headers)
        assert sixth_resp.status_code == 429

        # Admin key bypasses public demo rate limiter
        admin_resp = client.post(
            "/api/rfp/run",
            json={"sample": True},
            headers={**ip_headers, "X-Admin-Key": "admin-bypass-key"},
        )
        assert admin_resp.status_code == 200
        started_ids.append(admin_resp.json()["thread_id"])

        # Let background workers settle cleanly before lifespan teardown
        for tid in started_ids:
            _wait_until_awaiting_approval(client, tid)


def test_reload_paused_hitl_thread_and_409_export_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify reloading a paused HITL thread via `/api/rfp/state/{thread_id}` and 409 before approval."""
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "true")

    with TestClient(app) as client:
        # Reload seeded HITL thread directly via GET /api/rfp/state/{thread_id}
        state_resp = client.get(f"/api/rfp/state/{SEEDED_DEMO_THREAD_ID}")
        assert state_resp.status_code == 200
        payload = state_resp.json()
        assert payload["status"] == "awaiting_approval"
        assert payload["next"] == ["human_review"]

        bid_state = payload["state"]
        assert len(bid_state["requirements"]) == 15
        assert len(bid_state["fit_gap"]) == 15
        assert bid_state["safe_plan"] is not None
        assert "flowchart" in bid_state["safe_plan"]["mermaid"] or "graph" in bid_state["safe_plan"]["mermaid"]
        assert len(bid_state["risks"]) >= 1
        assert bid_state["human_approved"] is False

        # Guardrail #4: exporting before human approval must return 409 Conflict
        xlsx_409 = client.get(f"/api/rfp/export/{SEEDED_DEMO_THREAD_ID}/xlsx")
        assert xlsx_409.status_code == 409
        docx_409 = client.get(f"/api/rfp/export/{SEEDED_DEMO_THREAD_ID}/docx")
        assert docx_409.status_code == 409
