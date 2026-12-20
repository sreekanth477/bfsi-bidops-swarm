"""Lightweight `rfp_runs` run-metadata index stored alongside the LangGraph `SqliteSaver` DB.

The checkpointer holds the full (masked) `BidOpsState`; this table only holds cheap summary
metrics so the Thread History Sidebar can render without deserializing every checkpoint.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from pathlib import Path
import sqlite3
import threading
from typing import Any, Literal

from pydantic import BaseModel

from backend.graph.state import BidOpsState, Severity, StepEvent

logger = logging.getLogger(__name__)

RunStatus = Literal["running", "awaiting_approval", "approved", "exported", "error"]
RUN_STATUSES: frozenset[str] = frozenset(
    {"running", "awaiting_approval", "approved", "exported", "error"}
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS rfp_runs (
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
CREATE INDEX IF NOT EXISTS idx_rfp_runs_updated_at ON rfp_runs (updated_at DESC);
"""

_COLUMNS = (
    "thread_id, rfp_filename, status, requirement_count, critical_risk_count, "
    "estimated_usd, is_seeded_demo, owner_session, created_at, updated_at"
)


class RunSummary(BaseModel):
    """One row of `rfp_runs`. `owner_session` is internal and never returned to clients."""

    thread_id: str
    rfp_filename: str
    status: RunStatus
    requirement_count: int = 0
    critical_risk_count: int = 0
    estimated_usd: float = 0.0
    is_seeded_demo: bool = False
    owner_session: str | None = None
    created_at: str
    updated_at: str

    def public_dict(self) -> dict[str, Any]:
        return self.model_dump(exclude={"owner_session"})


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def status_for_step_event(event: StepEvent) -> RunStatus | None:
    """Map a graph `StepEvent` to an `rfp_runs.status` transition (or `None` for no change)."""
    if event.status == "error":
        return "error"
    if event.node == "human_review" and event.status == "interrupted":
        return "awaiting_approval"
    if event.node == "human_review" and event.status == "completed":
        return "approved"
    if event.node == "export" and event.status == "export_ready":
        return "exported"
    return None


def metrics_from_state(state: BidOpsState) -> dict[str, Any]:
    usage = state.token_usage or {}
    try:
        usd = float(usage.get("estimated_usd", 0.0) or 0.0)
    except (TypeError, ValueError):
        usd = 0.0
    return {
        "requirement_count": len(state.requirements),
        "critical_risk_count": sum(1 for r in state.risks if r.severity is Severity.CRITICAL),
        "estimated_usd": round(usd, 6),
    }


class RunIndex:
    """Thread-safe accessor for the `rfp_runs` table (own connection, same DB file)."""

    def __init__(self, db_path: str | Path) -> None:
        raw = str(db_path)
        if raw != ":memory:":
            Path(raw).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._closed = False
        self._conn = sqlite3.connect(raw, check_same_thread=False, timeout=10.0)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    # ------------------------------------------------------------------ internals

    def _execute(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            if self._closed:
                return []
            try:
                cur = self._conn.execute(sql, params)
                rows = cur.fetchall()
                self._conn.commit()
                return rows
            except sqlite3.ProgrammingError:
                # Connection closed underneath a late background worker; ignore.
                return []

    @staticmethod
    def _row_to_summary(row: sqlite3.Row) -> RunSummary:
        return RunSummary(
            thread_id=row["thread_id"],
            rfp_filename=row["rfp_filename"],
            status=row["status"],
            requirement_count=int(row["requirement_count"]),
            critical_risk_count=int(row["critical_risk_count"]),
            estimated_usd=float(row["estimated_usd"]),
            is_seeded_demo=bool(row["is_seeded_demo"]),
            owner_session=row["owner_session"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    # ------------------------------------------------------------------ writes

    def upsert_start(
        self,
        thread_id: str,
        *,
        rfp_filename: str,
        status: RunStatus = "running",
        is_seeded_demo: bool = False,
        owner_session: str | None = None,
    ) -> None:
        now = _now_iso()
        self._execute(
            f"""
            INSERT INTO rfp_runs ({_COLUMNS})
            VALUES (?, ?, ?, 0, 0, 0.0, ?, ?, ?, ?)
            ON CONFLICT(thread_id) DO UPDATE SET
                rfp_filename   = excluded.rfp_filename,
                status         = excluded.status,
                is_seeded_demo = MAX(rfp_runs.is_seeded_demo, excluded.is_seeded_demo),
                updated_at     = excluded.updated_at
            """,
            (thread_id, rfp_filename, status, int(is_seeded_demo), owner_session, now, now),
        )

    def set_status(self, thread_id: str, status: RunStatus) -> None:
        if status not in RUN_STATUSES:
            raise ValueError(f"Unknown run status '{status}'")
        self._execute(
            "UPDATE rfp_runs SET status = ?, updated_at = ? WHERE thread_id = ?",
            (status, _now_iso(), thread_id),
        )

    def sync_metrics(self, state: BidOpsState, *, status: RunStatus | None = None) -> None:
        m = metrics_from_state(state)
        if status is not None:
            self._execute(
                """
                UPDATE rfp_runs SET requirement_count = ?, critical_risk_count = ?,
                    estimated_usd = ?, status = ?, updated_at = ?
                WHERE thread_id = ?
                """,
                (
                    m["requirement_count"],
                    m["critical_risk_count"],
                    m["estimated_usd"],
                    status,
                    _now_iso(),
                    state.thread_id,
                ),
            )
        else:
            self._execute(
                """
                UPDATE rfp_runs SET requirement_count = ?, critical_risk_count = ?,
                    estimated_usd = ?, updated_at = ?
                WHERE thread_id = ?
                """,
                (
                    m["requirement_count"],
                    m["critical_risk_count"],
                    m["estimated_usd"],
                    _now_iso(),
                    state.thread_id,
                ),
            )

    def apply_step_event(self, event: StepEvent) -> RunStatus | None:
        """LangGraph event hook: advance `status` on HITL pause, approval, export, or error."""
        new_status = status_for_step_event(event)
        if new_status is not None:
            self.set_status(event.thread_id, new_status)
        return new_status

    def mark_seeded(self, thread_id: str) -> None:
        self._execute(
            "UPDATE rfp_runs SET is_seeded_demo = 1 WHERE thread_id = ?",
            (thread_id,),
        )

    def delete(self, thread_id: str) -> bool:
        with self._lock:
            if self._closed:
                return False
            cur = self._conn.execute("DELETE FROM rfp_runs WHERE thread_id = ?", (thread_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------ reads

    def get(self, thread_id: str) -> RunSummary | None:
        rows = self._execute(
            f"SELECT {_COLUMNS} FROM rfp_runs WHERE thread_id = ?",
            (thread_id,),
        )
        return self._row_to_summary(rows[0]) if rows else None

    def list_recent(
        self,
        limit: int = 30,
        *,
        owner_session: str | None = None,
        scope_to_owner: bool = False,
    ) -> list[RunSummary]:
        """Recent runs, `updated_at DESC`. With `scope_to_owner`, only seeded + caller-owned runs."""
        capped = max(1, min(int(limit), 30))
        if scope_to_owner:
            rows = self._execute(
                f"""
                SELECT {_COLUMNS} FROM rfp_runs
                WHERE is_seeded_demo = 1 OR (owner_session IS NOT NULL AND owner_session = ?)
                ORDER BY updated_at DESC LIMIT ?
                """,
                (owner_session or "", capped),
            )
        else:
            rows = self._execute(
                f"SELECT {_COLUMNS} FROM rfp_runs ORDER BY updated_at DESC LIMIT ?",
                (capped,),
            )
        return [self._row_to_summary(r) for r in rows]

    def known_thread_ids(self) -> set[str]:
        return {str(r["thread_id"]) for r in self._execute("SELECT thread_id FROM rfp_runs")}

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._conn.close()
            except Exception:  # pragma: no cover - defensive
                logger.debug("rfp_runs connection close failed", exc_info=True)
