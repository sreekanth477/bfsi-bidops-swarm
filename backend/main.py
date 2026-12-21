"""FastAPI HTTP & Server-Sent Events (SSE) entrypoint for BFSI BidOps Swarm."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import hmac
import logging
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, AsyncIterator
import uuid

from dotenv import load_dotenv
from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from langgraph.types import Command
from sse_starlette.sse import EventSourceResponse
from starlette.datastructures import UploadFile

from backend.exporters.clarifications_excel import write_clarifications
from backend.exporters.proposal_docx import write_brief
from backend.exporters.rtm_excel import write_rtm
from backend.graph.state import (
    ApprovalPayload,
    BidOpsState,
    RunRequest,
    RunResponse,
    StepEvent,
)
from backend.graph.workflow import build_graph, make_checkpointer
from backend.history import RunIndex, RunStatus
from backend.kb_client import get_kb_client
from backend.llm import GeminiLLM, LLMRouter, MockLLM, is_mock_llm_enabled
from backend.parser.docling_ingest import SAMPLE_RFP_PATH, ingest_document_with_metadata

load_dotenv(override=False)

logger = logging.getLogger(__name__)

_TERMINAL_STEP_STATUSES: frozenset[str] = frozenset(
    {"interrupted", "export_ready", "halted_no_bid", "error"}
)
_ALLOWED_UPLOAD_SUFFIXES: frozenset[str] = frozenset({".pdf", ".docx", ".md", ".markdown"})
_THREAD_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# --------------------------------------------------------------------------- Public demo mode
SEEDED_DEMO_THREAD_ID = "demo-trade-finance-v1"
PUBLIC_DEMO_RUNS_PER_MINUTE = 5
PUBLIC_DEMO_MAX_UPLOAD_MB = 5
_MULTIPART_OVERHEAD_BYTES = 64 * 1024
_TRUTHY: frozenset[str] = frozenset({"1", "true", "yes", "on"})


def _public_demo_mode() -> bool:
    return os.getenv("PUBLIC_DEMO_MODE", "false").strip().lower() in _TRUTHY


def _is_admin(request: Request) -> bool:
    """True only when `X-Admin-Key` matches a non-empty `ADMIN_API_KEY` (constant-time)."""
    expected = os.getenv("ADMIN_API_KEY", "").strip()
    provided = request.headers.get("x-admin-key", "").strip()
    if not expected or not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def _effective_mock(request: Request | None) -> bool:
    """Public demo forces the deterministic MockLLM ($0 spend) unless a valid admin key is sent."""
    if is_mock_llm_enabled():
        return True
    if _public_demo_mode():
        return request is None or not _is_admin(request)
    return False


def _demo_session(request: Request) -> str | None:
    raw = request.headers.get("x-demo-session", "").strip()
    return raw if raw and _THREAD_ID_RE.fullmatch(raw) else None


def _max_upload_mb() -> int:
    try:
        max_mb = max(1, int(os.getenv("MAX_UPLOAD_MB", "25")))
    except ValueError:
        max_mb = 25
    if _public_demo_mode():
        max_mb = min(max_mb, PUBLIC_DEMO_MAX_UPLOAD_MB)
    return max_mb


def _make_llm(mock: bool) -> LLMRouter:
    if mock:
        return LLMRouter(MockLLM(), mock=True)
    return LLMRouter(GeminiLLM(), mock=False)


@dataclass
class _RunRecord:
    thread_id: str
    initial_state: BidOpsState | None = None
    history: list[StepEvent] = field(default_factory=list)
    subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[StepEvent]]] = field(
        default_factory=list
    )
    running: bool = False
    phase: str = "initial"  # "initial" | "approval"
    error: str | None = None


def _phase_terminals(phase: str) -> frozenset[str]:
    if phase == "approval":
        return frozenset({"export_ready", "error"})
    return _TERMINAL_STEP_STATUSES


class RunBus:
    """Thread-safe in-memory event bus with full replay history per `thread_id`."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runs: dict[str, _RunRecord] = {}

    def create_run(self, thread_id: str, initial_state: BidOpsState) -> None:
        with self._lock:
            self._runs[thread_id] = _RunRecord(
                thread_id=thread_id,
                initial_state=initial_state,
                running=True,
                phase="initial",
            )

    def has_run(self, thread_id: str) -> bool:
        with self._lock:
            return thread_id in self._runs

    def get_record(self, thread_id: str) -> _RunRecord | None:
        with self._lock:
            rec = self._runs.get(thread_id)
            if rec is None:
                return None
            return _RunRecord(
                thread_id=rec.thread_id,
                initial_state=rec.initial_state,
                history=list(rec.history),
                running=rec.running,
                phase=rec.phase,
                error=rec.error,
            )

    def set_running(
        self,
        thread_id: str,
        running: bool,
        *,
        phase: str | None = None,
        error: str | None = None,
    ) -> None:
        with self._lock:
            rec = self._runs.setdefault(thread_id, _RunRecord(thread_id=thread_id))
            rec.running = running
            if phase is not None:
                rec.phase = phase
            if error is not None:
                rec.error = error

    def publish(self, event: StepEvent) -> None:
        with self._lock:
            rec = self._runs.setdefault(event.thread_id, _RunRecord(thread_id=event.thread_id))
            rec.history.append(event)
            for loop, queue in list(rec.subscribers):
                try:
                    loop.call_soon_threadsafe(queue.put_nowait, event)
                except RuntimeError:
                    pass

    def subscribe(
        self,
        thread_id: str,
        loop: asyncio.AbstractEventLoop,
    ) -> tuple[list[StepEvent], asyncio.Queue[StepEvent] | None, frozenset[str]]:
        with self._lock:
            rec = self._runs.get(thread_id)
            if rec is None:
                return [], None, _TERMINAL_STEP_STATUSES
            snapshot = list(rec.history)
            terminals = _phase_terminals(rec.phase)
            if snapshot and snapshot[-1].status in terminals:
                return snapshot, None, terminals
            queue: asyncio.Queue[StepEvent] = asyncio.Queue()
            rec.subscribers.append((loop, queue))
            return snapshot, queue, terminals

    def unsubscribe(
        self,
        thread_id: str,
        loop: asyncio.AbstractEventLoop,
        queue: asyncio.Queue[StepEvent],
    ) -> None:
        with self._lock:
            rec = self._runs.get(thread_id)
            if rec is not None:
                try:
                    rec.subscribers.remove((loop, queue))
                except ValueError:
                    pass

    def remove(self, thread_id: str) -> None:
        with self._lock:
            self._runs.pop(thread_id, None)


class _RuntimeManager:
    """Lazily initializes `(checkpointer, run_index, graphs, bus)` against current env vars.

    Two compiled graphs (live + mock LLM) share ONE `SqliteSaver`, so public-demo requests can
    be forced onto the deterministic MockLLM without forking checkpoint storage.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._env_key: tuple[str, ...] | None = None
        self._checkpointer: Any = None
        self._run_index: RunIndex | None = None
        self._graphs: dict[bool, Any] = {}
        self.bus = RunBus()

    @staticmethod
    def _current_key() -> tuple[str, ...]:
        return (
            os.getenv("CHECKPOINT_DB", "./checkpoints/bidops.sqlite"),
            os.getenv("KB_CLIENT", "mcp").strip().lower(),
            os.getenv("QDRANT_PATH", "./.qdrant_local"),
            os.getenv("KB_DIR", "./knowledge_base"),
            os.getenv("COLLECTION_NAME", "bfsi_reference_arch"),
            os.getenv("EMBEDDINGS", "fastembed"),
        )

    def _close_locked(self) -> None:
        if self._checkpointer is not None:
            conn = getattr(self._checkpointer, "conn", None)
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        if self._run_index is not None:
            self._run_index.close()
        self._checkpointer = None
        self._run_index = None
        self._graphs = {}
        self._env_key = None

    def _ensure_locked(self) -> None:
        key = self._current_key()
        if self._checkpointer is None or self._env_key != key:
            self._close_locked()
            self._checkpointer = make_checkpointer(key[0])
            self._run_index = RunIndex(key[0])
            self._env_key = key

    def get_graph(self, force_mock: bool = False) -> tuple[Any, Any, RunBus]:
        use_mock = force_mock or is_mock_llm_enabled()
        with self._lock:
            self._ensure_locked()
            graph = self._graphs.get(use_mock)
            if graph is None:
                graph = build_graph(
                    checkpointer=self._checkpointer,
                    kb_client=get_kb_client(),
                    llm=_make_llm(use_mock),
                    event_sink=self.bus.publish,
                    run_index=self._run_index,
                )
                self._graphs[use_mock] = graph
            return self._checkpointer, graph, self.bus

    def get_run_index(self) -> RunIndex:
        with self._lock:
            self._ensure_locked()
            assert self._run_index is not None
            return self._run_index

    def close(self) -> None:
        with self._lock:
            self._close_locked()


_runtime = _RuntimeManager()


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    if _public_demo_mode():
        # Deterministic, offline retrieval for the public demo (no model downloads / drift).
        os.environ["EMBEDDINGS"] = "hash"
    _runtime.get_graph()
    try:
        await asyncio.to_thread(_backfill_run_index)
    except Exception:
        logger.exception("rfp_runs backfill failed")
    if _public_demo_mode():
        try:
            await asyncio.to_thread(_seed_demo_thread)
        except Exception:
            logger.exception("Public demo seeding of '%s' failed", SEEDED_DEMO_THREAD_ID)
    try:
        yield
    finally:
        _rate_limiter.clear()
        _demo_rate_limiter.clear()
        _runtime.close()


app = FastAPI(
    title="BFSI BidOps Swarm API",
    version="0.1.0",
    lifespan=_lifespan,
)

def _csv_env(name: str) -> list[str]:
    return [part.strip().rstrip("/") for part in os.getenv(name, "").split(",") if part.strip()]


# `ALLOWED_ORIGINS` (Vercel app URL, smart-sree-solutions, ...) + legacy `CORS_ORIGINS`.
_cors_origins = list(
    dict.fromkeys(
        [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            *_csv_env("ALLOWED_ORIGINS"),
            *_csv_env("CORS_ORIGINS"),
        ]
    )
)

class _DynamicCORSMiddleware(CORSMiddleware):
    """Honors `ALLOWED_ORIGINS` / `CORS_ORIGINS` dynamically (including runtime/test updates)."""

    def is_allowed_origin(self, origin: str) -> bool:
        if super().is_allowed_origin(origin):
            return True
        normalized = origin.rstrip("/")
        dynamic = {*_csv_env("ALLOWED_ORIGINS"), *_csv_env("CORS_ORIGINS")}
        return normalized in dynamic


app.add_middleware(
    _DynamicCORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=r"^https://bfsi-bidops-swarm(-[a-z0-9-]+)?\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "Authorization",
        "X-API-Key",
        "X-Admin-Key",
        "X-Demo-Session",
    ],
)


class _SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, rpm: int) -> bool:
        if rpm <= 0:
            return True
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= rpm:
                return False
            q.append(now)
            return True

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


_rate_limiter = _SlidingWindowRateLimiter()
# Separate bucket so the strict public-demo quota never mixes with the private RATE_LIMIT_RPM.
_demo_rate_limiter = _SlidingWindowRateLimiter()


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@app.middleware("http")
async def _security_and_auth_middleware(request: Request, call_next: Any) -> Response:
    # Optional Bearer / X-API-Key gate when API_AUTH_TOKEN is configured.
    expected_token = os.getenv("API_AUTH_TOKEN", "").strip()
    if expected_token and request.url.path.startswith("/api/rfp") and request.method != "OPTIONS":
        auth_hdr = request.headers.get("authorization", "")
        bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
        api_key = request.headers.get("x-api-key", "").strip()
        provided = bearer or api_key
        if not provided or not hmac.compare_digest(provided, expected_token):
            return JSONResponse(
                status_code=401,
                content={"detail": "Unauthorized: valid API token required."},
            )

    response: Response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.url.path.startswith("/api/rfp"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def _validate_thread_id(thread_id: str) -> str:
    if not _THREAD_ID_RE.fullmatch(thread_id):
        raise HTTPException(
            status_code=400,
            detail="Invalid thread_id format. Expected 1-64 alphanumeric, '-' or '_' characters.",
        )
    return thread_id


def _safe_output_subdir(thread_id: str) -> Path:
    _validate_thread_id(thread_id)
    base = Path(os.getenv("OUTPUT_DIR", "./output")).resolve()
    target = (base / thread_id).resolve()
    if not target.is_relative_to(base):
        raise HTTPException(status_code=400, detail="Invalid thread_id path.")
    return target


def _validate_upload_bytes(suffix: str, content: bytes) -> None:
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    max_mb = _max_upload_mb()
    max_bytes = max_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded file exceeds {max_mb} MB limit.",
        )
    if suffix == ".pdf" and not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Invalid PDF file header.")
    if suffix == ".docx" and not content.startswith(b"PK\x03\x04"):
        raise HTTPException(status_code=400, detail="Invalid DOCX archive header.")
    if suffix in {".md", ".markdown"}:
        try:
            content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="Markdown upload must be valid UTF-8.") from exc


def _thread_config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def _parse_client_terms_str(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _inspect_thread_state(
    graph: Any,
    bus: RunBus,
    thread_id: str,
) -> tuple[BidOpsState, list[str], str]:
    """Load `BidOpsState`, pending `next` nodes, and lifecycle `status` for `thread_id`."""
    snap = graph.get_state(_thread_config(thread_id))
    rec = bus.get_record(thread_id)

    has_checkpoint = snap is not None and bool(getattr(snap, "values", None))
    if not has_checkpoint:
        if rec is not None and rec.initial_state is not None:
            status = "error" if rec.error else "running"
            return rec.initial_state, [], status
        raise HTTPException(status_code=404, detail=f"Unknown thread_id '{thread_id}'")

    bid_state = (
        snap.values
        if isinstance(snap.values, BidOpsState)
        else BidOpsState.model_validate(snap.values)
    )
    next_nodes = list(getattr(snap, "next", ()) or ())
    tasks = getattr(snap, "tasks", ()) or ()
    has_interrupt = any(bool(getattr(t, "interrupts", None)) for t in tasks)
    is_running = rec.running if rec is not None else False

    if rec is not None and rec.error:
        status = "error"
    elif bid_state.human_approved and (bid_state.exports or not next_nodes):
        status = "completed"
    elif has_interrupt or ("human_review" in next_nodes and not is_running):
        status = "awaiting_approval"
    elif is_running or next_nodes:
        status = "running"
    else:
        status = "completed"

    return bid_state, next_nodes, status


def _run_status_from_inspect(bid_state: BidOpsState, status: str, running: bool) -> RunStatus:
    """Translate `_inspect_thread_state` lifecycle to an `rfp_runs.status` value."""
    if status == "awaiting_approval":
        return "awaiting_approval"
    if status == "completed":
        if (
            bid_state.stop_on_no_bid
            and bid_state.go_no_go is not None
            and bid_state.go_no_go.decision == "NO_BID"
        ):
            return "exported"
        return "exported" if bid_state.exports else "approved"
    if status == "running" and running:
        return "running"
    return "error"  # error, or an orphaned run with no live worker after restart


def _sync_index_from_checkpoint(graph: Any, run_index: RunIndex, thread_id: str) -> None:
    try:
        snap = graph.get_state(_thread_config(thread_id))
        values = getattr(snap, "values", None)
        if not values:
            return
        bid_state = values if isinstance(values, BidOpsState) else BidOpsState.model_validate(values)
        status_override: RunStatus | None = None
        if (
            bid_state.stop_on_no_bid
            and bid_state.go_no_go is not None
            and bid_state.go_no_go.decision == "NO_BID"
            and not bid_state.human_approved
        ):
            status_override = "exported"
        run_index.sync_metrics(bid_state, status=status_override)
    except Exception:
        logger.exception("Failed to sync rfp_runs metrics for thread %s", thread_id)


def _execute_graph_worker(
    graph: Any,
    bus: RunBus,
    run_index: RunIndex,
    thread_id: str,
    initial_state: BidOpsState,
) -> None:
    t0 = time.perf_counter()
    try:
        graph.invoke(initial_state, _thread_config(thread_id))
        bus.set_running(thread_id, running=False)
        _sync_index_from_checkpoint(graph, run_index, thread_id)
    except BaseException as exc:
        bus.set_running(thread_id, running=False, error=str(exc))
        run_index.set_status(thread_id, "error")
        rec = bus.get_record(thread_id)
        if not rec or not rec.history or rec.history[-1].status != "error":
            bus.publish(
                StepEvent(
                    thread_id=thread_id,
                    node="workflow",
                    status="error",
                    elapsed_ms=max(0, int((time.perf_counter() - t0) * 1000)),
                    summary={"error": str(exc)},
                )
            )


def _backfill_run_index(limit: int = 50) -> None:
    """Index checkpointed threads created before `rfp_runs` existed (one-time, bounded)."""
    cp, graph, bus = _runtime.get_graph()
    run_index = _runtime.get_run_index()
    conn = getattr(cp, "conn", None)
    if conn is None:
        return
    try:
        rows = conn.execute(
            "SELECT thread_id FROM checkpoints GROUP BY thread_id ORDER BY MAX(rowid) DESC LIMIT ?",
            (limit,),
        ).fetchall()
    except Exception:
        return
    known = run_index.known_thread_ids()
    for row in rows:
        tid = str(row[0]) if row and row[0] else ""
        if not tid or tid in known or not _THREAD_ID_RE.fullmatch(tid):
            continue
        try:
            bid_state, _next_nodes, status = _inspect_thread_state(graph, bus, tid)
        except Exception:
            continue
        rec = bus.get_record(tid)
        run_index.upsert_start(
            tid,
            rfp_filename=bid_state.rfp_name or tid,
            status=_run_status_from_inspect(bid_state, status, bool(rec and rec.running)),
            is_seeded_demo=(tid == SEEDED_DEMO_THREAD_ID),
        )
        run_index.sync_metrics(bid_state)


def _seed_demo_thread() -> None:
    """Seed the deterministic Trade Finance demo run (paused at the HITL gate) if missing.

    Always uses the MockLLM graph ($0 spend). The synthetic sample RFP flows through the same
    Docling ingest + PII masking pre-processor as any other run (Guardrail #3).
    Automatically refreshes a pre-Priority-2 seeded checkpoint if `go_no_go` is absent.
    """
    cp, graph, bus = _runtime.get_graph(force_mock=True)
    run_index = _runtime.get_run_index()
    tid = SEEDED_DEMO_THREAD_ID

    snap = graph.get_state(_thread_config(tid))
    if snap is not None and getattr(snap, "values", None):
        bid_state, _next_nodes, status = _inspect_thread_state(graph, bus, tid)
        if bid_state.go_no_go is not None and bid_state.clarification_questions:
            if run_index.get(tid) is None:
                run_index.upsert_start(
                    tid,
                    rfp_filename=bid_state.rfp_name,
                    status=_run_status_from_inspect(bid_state, status, running=False),
                    is_seeded_demo=True,
                )
            run_index.mark_seeded(tid)
            run_index.sync_metrics(bid_state)
            return

        # Upgrade stale seeded checkpoint so the Go/No-Go Scorecard & Pre-Bid Q&A tab appear.
        delete_fn = getattr(cp, "delete_thread", None)
        if callable(delete_fn):
            try:
                delete_fn(tid)
            except Exception:
                logger.debug("Could not delete stale seeded checkpoint '%s' before refresh", tid)
        bus.remove(tid)

    chunks, redaction_counts, ingestion_warnings = ingest_document_with_metadata(SAMPLE_RFP_PATH)
    initial_state = BidOpsState(
        thread_id=tid,
        rfp_name=SAMPLE_RFP_PATH.name,
        chunks=chunks,
        redaction_counts=redaction_counts,
        ingestion_warnings=ingestion_warnings,
    )
    run_index.upsert_start(
        tid, rfp_filename=SAMPLE_RFP_PATH.name, status="running", is_seeded_demo=True
    )
    bus.create_run(tid, initial_state)
    _execute_graph_worker(graph, bus, run_index, tid, initial_state)
    logger.info("Seeded public demo thread '%s'", tid)


def _fork_seeded_thread(
    graph: Any,
    bus: RunBus,
    run_index: RunIndex,
    source_thread_id: str,
    owner_session: str | None,
) -> str:
    """Copy the paused seeded demo into a fresh thread paused at `human_review`.

    Keeps `demo-trade-finance-v1` pristine for every public visitor while still letting each
    visitor exercise the full HITL approve -> export flow on their own copy.
    """
    snap = graph.get_state(_thread_config(source_thread_id))
    src = (
        snap.values
        if isinstance(snap.values, BidOpsState)
        else BidOpsState.model_validate(snap.values)
    )
    new_tid = f"demo-{uuid.uuid4().hex[:10]}"
    forked = src.model_copy(
        update={"thread_id": new_tid, "human_approved": False, "approver": None, "exports": {}}
    )
    run_index.upsert_start(
        new_tid, rfp_filename=src.rfp_name, status="running", owner_session=owner_session
    )
    bus.create_run(new_tid, forked)
    cfg = _thread_config(new_tid)
    # Write the forked state as if `red_team_reviewer` just produced it; the conditional edge
    # then routes to `human_review`, and `invoke(None)` re-enters the HITL interrupt.
    graph.update_state(
        cfg,
        {name: getattr(forked, name) for name in BidOpsState.model_fields},
        as_node="red_team_reviewer",
    )
    graph.invoke(None, cfg)
    bus.set_running(new_tid, running=False)
    run_index.sync_metrics(forked)
    return new_tid


# --------------------------------------------------------------------------- HTTP Endpoints


@app.get("/api/health")
async def health(request: Request) -> dict[str, Any]:
    kb_indexed: int | None = None
    checkpoint_db_ok = True
    seeded_demo_thread_id: str | None = None
    public_demo = _public_demo_mode()
    try:
        cp, _graph, _bus = _runtime.get_graph()
        conn = getattr(cp, "conn", None)
        if conn is not None:
            conn.execute("SELECT 1").fetchone()
        if public_demo:
            seeded = _runtime.get_run_index().get(SEEDED_DEMO_THREAD_ID)
            if seeded is not None and seeded.is_seeded_demo:
                seeded_demo_thread_id = seeded.thread_id
    except Exception:
        checkpoint_db_ok = False

    try:
        kb = get_kb_client()
        store = getattr(kb, "_store", None)
        if store is not None and hasattr(store, "count"):
            kb_indexed = int(store.count())
    except Exception:
        kb_indexed = None

    return {
        "status": "ok",
        "public_demo_mode": public_demo,
        "seeded_demo_thread_id": seeded_demo_thread_id,
        "mock_llm": _effective_mock(request),
        "kb_indexed": kb_indexed,
        "checkpoint_db_ok": checkpoint_db_ok,
    }


@app.get("/api/rfp/threads")
async def list_rfp_threads(request: Request, limit: int = 30) -> dict[str, Any]:
    """Recent runs from `rfp_runs` (`updated_at DESC`, max 30) for the Thread History Sidebar.

    In public demo mode, anonymous callers only see the seeded demo plus runs started from
    their own browser session (`X-Demo-Session`), so visitors never see each other's uploads.
    """
    run_index = _runtime.get_run_index()
    public_demo = _public_demo_mode()
    runs = run_index.list_recent(
        limit,
        owner_session=_demo_session(request),
        scope_to_owner=public_demo and not _is_admin(request),
    )
    return {"threads": [r.public_dict() for r in runs], "public_demo_mode": public_demo}


@app.delete("/api/rfp/threads/{thread_id}")
async def delete_rfp_thread(thread_id: str) -> dict[str, Any]:
    _validate_thread_id(thread_id)
    if _public_demo_mode():
        raise HTTPException(
            status_code=403,
            detail="Deleting saved runs is disabled in the public demo.",
        )
    cp, graph, bus = _runtime.get_graph()
    run_index = _runtime.get_run_index()
    summary = run_index.get(thread_id)
    if summary is None:
        # Raises 404 when neither the index nor the checkpointer knows this thread.
        _inspect_thread_state(graph, bus, thread_id)
    elif summary.is_seeded_demo:
        raise HTTPException(status_code=403, detail="The seeded demo run cannot be deleted.")

    rec = bus.get_record(thread_id)
    if rec is not None and rec.running:
        raise HTTPException(
            status_code=409,
            detail=f"Thread '{thread_id}' is still running; retry once it pauses or completes.",
        )

    run_index.delete(thread_id)
    delete_fn = getattr(cp, "delete_thread", None)
    if callable(delete_fn):
        try:
            await asyncio.to_thread(delete_fn, thread_id)
        except Exception:
            logger.exception("Checkpoint delete failed for thread %s", thread_id)
    bus.remove(thread_id)
    return {"deleted": thread_id}


@app.post("/api/rfp/run", response_model=RunResponse)
async def run_rfp(request: Request) -> RunResponse:
    public_demo = _public_demo_mode()
    is_admin = _is_admin(request)
    client_ip = _client_ip(request)
    if public_demo and not is_admin:
        allowed = _demo_rate_limiter.allow(client_ip, PUBLIC_DEMO_RUNS_PER_MINUTE)
    else:
        try:
            rpm = int(os.getenv("RATE_LIMIT_RPM", "10"))
        except ValueError:
            rpm = 10
        allowed = _rate_limiter.allow(client_ip, rpm)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded for RFP runs. Please wait a minute and retry.",
        )

    # Reject oversized bodies before buffering them (exact per-file check runs after read).
    max_mb = _max_upload_mb()
    raw_len = (request.headers.get("content-length") or "").strip()
    if raw_len.isdigit() and int(raw_len) > max_mb * 1024 * 1024 + _MULTIPART_OVERHEAD_BYTES:
        raise HTTPException(status_code=413, detail=f"Uploaded file exceeds {max_mb} MB limit.")

    _cp, graph, bus = _runtime.get_graph(force_mock=_effective_mock(request))
    run_index = _runtime.get_run_index()
    thread_id = uuid.uuid4().hex[:12]

    content_type = (request.headers.get("content-type") or "").lower()
    doc_path: Path | None = None
    rfp_name = ""
    client_terms: list[str] = []
    stop_on_no_bid = False

    if "multipart/form-data" in content_type:
        form = await request.form()
        terms_val = form.get("client_terms")
        if isinstance(terms_val, str):
            client_terms.extend(_parse_client_terms_str(terms_val))
        stop_on_no_bid = str(form.get("stop_on_no_bid") or "").strip().lower() in _TRUTHY

        upload = form.get("file")
        sample_flag = str(form.get("sample") or "").strip().lower() in {"1", "true", "yes"}

        if isinstance(upload, UploadFile) and upload.filename:
            safe_name = Path(upload.filename).name
            suffix = Path(safe_name).suffix.lower()
            if suffix not in _ALLOWED_UPLOAD_SUFFIXES:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unsupported file extension '{suffix}'. Upload .pdf, .docx, or .md.",
                )
            upload_dir = Path(os.getenv("OUTPUT_DIR", "./output")).resolve() / "_uploads" / thread_id
            upload_dir.mkdir(parents=True, exist_ok=True)
            dest = (upload_dir / safe_name).resolve()
            if not dest.is_relative_to(upload_dir):
                raise HTTPException(status_code=400, detail="Invalid upload filename.")
            content_bytes = await upload.read()
            _validate_upload_bytes(suffix, content_bytes)
            dest.write_bytes(content_bytes)
            doc_path = dest
            rfp_name = safe_name
        elif sample_flag:
            doc_path = SAMPLE_RFP_PATH
            rfp_name = SAMPLE_RFP_PATH.name
        else:
            raise HTTPException(
                status_code=400,
                detail="Multipart request must provide a 'file' upload or 'sample=true'.",
            )
    else:
        raw_body = await request.body()
        try:
            run_req = (
                RunRequest.model_validate_json(raw_body)
                if raw_body.strip()
                else RunRequest(sample=True)
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Invalid RunRequest JSON: {exc}") from exc

        client_terms.extend(run_req.client_terms)
        stop_on_no_bid = bool(run_req.stop_on_no_bid)
        if not run_req.sample:
            raise HTTPException(
                status_code=400,
                detail="JSON /api/rfp/run requires {'sample': true} or a multipart file upload.",
            )
        doc_path = SAMPLE_RFP_PATH
        rfp_name = SAMPLE_RFP_PATH.name

    if doc_path is None or not doc_path.is_file():
        raise HTTPException(status_code=404, detail=f"RFP source file not found: {doc_path}")

    try:
        chunks, redaction_counts, ingestion_warnings = await asyncio.to_thread(
            ingest_document_with_metadata,
            doc_path,
            client_terms or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    initial_state = BidOpsState(
        thread_id=thread_id,
        rfp_name=rfp_name,
        chunks=chunks,
        redaction_counts=redaction_counts,
        ingestion_warnings=ingestion_warnings,
        stop_on_no_bid=stop_on_no_bid,
    )
    run_index.upsert_start(
        thread_id,
        rfp_filename=rfp_name,
        status="running",
        owner_session=_demo_session(request),
    )
    bus.create_run(thread_id, initial_state)
    worker = threading.Thread(
        target=_execute_graph_worker,
        args=(graph, bus, run_index, thread_id, initial_state),
        name=f"bidops-run-{thread_id}",
        daemon=True,
    )
    worker.start()
    return RunResponse(thread_id=thread_id)


@app.get("/api/rfp/stream/{thread_id}")
async def stream_rfp(thread_id: str) -> EventSourceResponse:
    _validate_thread_id(thread_id)
    _cp, graph, bus = _runtime.get_graph()

    if not bus.has_run(thread_id):
        # Allow reconnecting after restart if thread exists in SQLite checkpointer.
        bid_state, _next_nodes, status = _inspect_thread_state(graph, bus, thread_id)

        async def _synthesized_gen() -> AsyncIterator[dict[str, str]]:
            if status == "awaiting_approval":
                ev = StepEvent(
                    thread_id=thread_id,
                    node="human_review",
                    status="interrupted",
                    elapsed_ms=0,
                    summary={"fit_gap": len(bid_state.fit_gap)},
                )
                yield {"event": "step", "data": ev.model_dump_json()}
            elif status == "completed":
                if (
                    bid_state.stop_on_no_bid
                    and bid_state.go_no_go is not None
                    and bid_state.go_no_go.decision == "NO_BID"
                    and not bid_state.human_approved
                ):
                    ev = StepEvent(
                        thread_id=thread_id,
                        node="bid_qualifier",
                        status="halted_no_bid",
                        elapsed_ms=0,
                        summary={
                            "decision": bid_state.go_no_go.decision,
                            "score": bid_state.go_no_go.composite_score,
                            "clarifications": len(bid_state.clarification_questions),
                        },
                    )
                    yield {"event": "step", "data": ev.model_dump_json()}
                else:
                    ev = StepEvent(
                        thread_id=thread_id,
                        node="export",
                        status="export_ready",
                        elapsed_ms=0,
                        summary={"exports": bid_state.exports},
                    )
                    yield {"event": "step", "data": ev.model_dump_json()}

        return EventSourceResponse(_synthesized_gen())

    loop = asyncio.get_running_loop()
    history, queue, terminals = bus.subscribe(thread_id, loop)

    async def _event_gen() -> AsyncIterator[dict[str, str]]:
        try:
            for ev in history:
                yield {"event": "step", "data": ev.model_dump_json()}

            if queue is None:
                return

            while True:
                ev = await queue.get()
                yield {"event": "step", "data": ev.model_dump_json()}
                if ev.status in terminals:
                    return
        finally:
            if queue is not None:
                bus.unsubscribe(thread_id, loop, queue)

    return EventSourceResponse(_event_gen())


@app.get("/api/rfp/state/{thread_id}")
async def get_rfp_state(thread_id: str) -> dict[str, Any]:
    _validate_thread_id(thread_id)
    _cp, graph, bus = _runtime.get_graph()
    bid_state, next_nodes, status = _inspect_thread_state(graph, bus, thread_id)
    return {
        "state": bid_state.model_dump(),
        "next": next_nodes,
        "status": status,
    }


@app.post("/api/rfp/approve/{thread_id}")
async def approve_rfp(
    thread_id: str,
    request: Request,
    payload: ApprovalPayload = Body(default_factory=ApprovalPayload),
) -> dict[str, Any]:
    _validate_thread_id(thread_id)
    _cp, graph, bus = _runtime.get_graph(force_mock=_effective_mock(request))
    run_index = _runtime.get_run_index()
    _bid_state, _next_nodes, status = _inspect_thread_state(graph, bus, thread_id)

    if status != "awaiting_approval":
        raise HTTPException(
            status_code=409,
            detail=f"Thread '{thread_id}' is not awaiting human approval (current status: '{status}').",
        )

    target_id = thread_id
    summary = run_index.get(thread_id)
    if _public_demo_mode() and summary is not None and summary.is_seeded_demo:
        try:
            target_id = await asyncio.to_thread(
                _fork_seeded_thread, graph, bus, run_index, thread_id, _demo_session(request)
            )
        except Exception as exc:
            logger.exception("Failed to fork seeded demo thread")
            raise HTTPException(
                status_code=500, detail="Could not create a private copy of the seeded demo."
            ) from exc

    bus.set_running(target_id, running=True, phase="approval")
    try:
        await asyncio.to_thread(
            graph.invoke,
            Command(resume=payload.model_dump()),
            _thread_config(target_id),
        )
    except ValueError as exc:
        bus.set_running(target_id, running=False)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        bus.set_running(target_id, running=False, error=str(exc))
        run_index.set_status(target_id, "error")
        raise
    else:
        bus.set_running(target_id, running=False)
        _sync_index_from_checkpoint(graph, run_index, target_id)

    return {
        "thread_id": target_id,
        "forked_from": thread_id if target_id != thread_id else None,
        "exports": {
            "xlsx": f"/api/rfp/export/{target_id}/xlsx",
            "docx": f"/api/rfp/export/{target_id}/docx",
            "clarifications": f"/api/rfp/export/{target_id}/clarifications",
        },
    }


@app.get("/api/rfp/export/{thread_id}/{format}")
async def download_export(thread_id: str, format: str) -> FileResponse:
    _validate_thread_id(thread_id)
    fmt = format.strip().lower()
    if fmt not in {"xlsx", "docx", "clarifications"}:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown export format '{format}'. Expected 'xlsx', 'docx', or 'clarifications'.",
        )

    _cp, graph, bus = _runtime.get_graph()
    bid_state, _next_nodes, _status = _inspect_thread_state(graph, bus, thread_id)

    if fmt == "clarifications":
        if bid_state.go_no_go is None:
            raise HTTPException(
                status_code=409,
                detail=f"Pre-bid clarifications for thread '{thread_id}' are not ready until bid_qualifier completes.",
            )
        file_str = bid_state.exports.get("clarifications")
        file_path = Path(file_str) if file_str else None
        if file_path is None or not file_path.is_file():
            out_root = _safe_output_subdir(thread_id)
            out_root.mkdir(parents=True, exist_ok=True)
            file_path = await asyncio.to_thread(
                write_clarifications,
                bid_state,
                out_root / "prebid_clarifications.xlsx",
            )
        return FileResponse(
            path=file_path,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=f"prebid_clarifications_{thread_id}.xlsx",
        )

    # Guardrail #4: strict 409 before human approval gate is completed for RTM & Proposal Brief.
    if not bid_state.human_approved:
        raise HTTPException(
            status_code=409,
            detail=f"Exports for thread '{thread_id}' are locked until human approval (Guardrail #4).",
        )

    file_str = bid_state.exports.get(fmt)
    file_path = Path(file_str) if file_str else None

    if file_path is None or not file_path.is_file():
        out_root = _safe_output_subdir(thread_id)
        out_root.mkdir(parents=True, exist_ok=True)
        if fmt == "xlsx":
            file_path = await asyncio.to_thread(write_rtm, bid_state, out_root / "rtm.xlsx")
        else:
            file_path = await asyncio.to_thread(
                write_brief, bid_state, out_root / "proposal_brief.docx"
            )

    if fmt == "xlsx":
        return FileResponse(
            path=file_path,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=f"bidops_rtm_{thread_id}.xlsx",
        )
    return FileResponse(
        path=file_path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"bidops_brief_{thread_id}.docx",
    )
