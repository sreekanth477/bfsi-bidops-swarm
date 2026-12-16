"""FastAPI HTTP & Server-Sent Events (SSE) entrypoint for BFSI BidOps Swarm."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import hmac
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
from backend.kb_client import get_kb_client
from backend.llm import get_llm, is_mock_llm_enabled
from backend.parser.docling_ingest import SAMPLE_RFP_PATH, ingest_document_with_metadata

load_dotenv(override=False)

_TERMINAL_STEP_STATUSES: frozenset[str] = frozenset({"interrupted", "export_ready", "error"})
_ALLOWED_UPLOAD_SUFFIXES: frozenset[str] = frozenset({".pdf", ".docx", ".md", ".markdown"})
_THREAD_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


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


class _RuntimeManager:
    """Lazily initializes and refreshes `(checkpointer, graph, bus)` against current env vars."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._env_key: tuple[str, ...] | None = None
        self._checkpointer: Any = None
        self._graph: Any = None
        self.bus = RunBus()

    @staticmethod
    def _current_key() -> tuple[str, ...]:
        return (
            os.getenv("CHECKPOINT_DB", "./checkpoints/bidops.sqlite"),
            os.getenv("KB_CLIENT", "mcp").strip().lower(),
            os.getenv("MOCK_LLM", "true").strip().lower(),
            os.getenv("QDRANT_PATH", "./.qdrant_local"),
            os.getenv("KB_DIR", "./knowledge_base"),
            os.getenv("COLLECTION_NAME", "bfsi_reference_arch"),
            os.getenv("EMBEDDINGS", "fastembed"),
        )

    def get_graph(self) -> tuple[Any, Any, RunBus]:
        key = self._current_key()
        with self._lock:
            if self._graph is None or self._env_key != key:
                if self._checkpointer is not None:
                    conn = getattr(self._checkpointer, "conn", None)
                    if conn is not None:
                        try:
                            conn.close()
                        except Exception:
                            pass
                db_path = key[0]
                cp = make_checkpointer(db_path)
                graph = build_graph(
                    checkpointer=cp,
                    kb_client=get_kb_client(),
                    llm=get_llm(),
                    event_sink=self.bus.publish,
                )
                self._checkpointer = cp
                self._graph = graph
                self._env_key = key
            return self._checkpointer, self._graph, self.bus

    def close(self) -> None:
        with self._lock:
            if self._checkpointer is not None:
                conn = getattr(self._checkpointer, "conn", None)
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
            self._checkpointer = None
            self._graph = None
            self._env_key = None


_runtime = _RuntimeManager()


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    _runtime.get_graph()
    try:
        yield
    finally:
        _runtime.close()


app = FastAPI(
    title="BFSI BidOps Swarm API",
    version="0.1.0",
    lifespan=_lifespan,
)

_extra_cors = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "").split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", *_extra_cors],
    allow_origin_regex=r"^https://bfsi-bidops-swarm(-[a-z0-9-]+)?\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key"],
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


_rate_limiter = _SlidingWindowRateLimiter()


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
    try:
        max_mb = max(1, int(os.getenv("MAX_UPLOAD_MB", "25")))
    except ValueError:
        max_mb = 25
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


def _execute_graph_worker(
    graph: Any,
    bus: RunBus,
    thread_id: str,
    initial_state: BidOpsState,
) -> None:
    t0 = time.perf_counter()
    try:
        graph.invoke(initial_state, _thread_config(thread_id))
        bus.set_running(thread_id, running=False)
    except BaseException as exc:
        bus.set_running(thread_id, running=False, error=str(exc))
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


# --------------------------------------------------------------------------- HTTP Endpoints


@app.get("/api/health")
async def health() -> dict[str, Any]:
    kb_indexed: int | None = None
    checkpoint_db_ok = True
    try:
        cp, _graph, _bus = _runtime.get_graph()
        conn = getattr(cp, "conn", None)
        if conn is not None:
            conn.execute("SELECT 1").fetchone()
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
        "mock_llm": is_mock_llm_enabled(),
        "kb_indexed": kb_indexed,
        "checkpoint_db_ok": checkpoint_db_ok,
    }


@app.get("/api/rfp/threads")
async def list_rfp_threads(limit: int = 20) -> dict[str, Any]:
    cp, graph, bus = _runtime.get_graph()
    capped_limit = max(1, min(limit, 50))
    conn = getattr(cp, "conn", None)
    seen_ids: list[str] = []

    if conn is not None:
        try:
            rows = conn.execute(
                "SELECT thread_id FROM checkpoints GROUP BY thread_id ORDER BY MAX(rowid) DESC LIMIT ?",
                (capped_limit,),
            ).fetchall()
            seen_ids = [str(r[0]) for r in rows if r and r[0]]
        except Exception:
            seen_ids = []

    threads: list[dict[str, Any]] = []
    for tid in seen_ids:
        try:
            bid_state, _next_nodes, status = _inspect_thread_state(graph, bus, tid)
            threads.append(
                {
                    "thread_id": tid,
                    "rfp_name": bid_state.rfp_name,
                    "status": status,
                    "requirement_count": len(bid_state.requirements),
                    "human_approved": bid_state.human_approved,
                }
            )
        except HTTPException:
            continue

    return {"threads": threads}


@app.post("/api/rfp/run", response_model=RunResponse)
async def run_rfp(request: Request) -> RunResponse:
    try:
        rpm = int(os.getenv("RATE_LIMIT_RPM", "10"))
    except ValueError:
        rpm = 10
    if not _rate_limiter.allow(_client_ip(request), rpm):
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded for RFP runs. Please wait a minute and retry.",
        )

    _cp, graph, bus = _runtime.get_graph()
    thread_id = uuid.uuid4().hex[:12]

    content_type = (request.headers.get("content-type") or "").lower()
    doc_path: Path | None = None
    rfp_name = ""
    client_terms: list[str] = []

    if "multipart/form-data" in content_type:
        form = await request.form()
        terms_val = form.get("client_terms")
        if isinstance(terms_val, str):
            client_terms.extend(_parse_client_terms_str(terms_val))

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
    )
    bus.create_run(thread_id, initial_state)
    worker = threading.Thread(
        target=_execute_graph_worker,
        args=(graph, bus, thread_id, initial_state),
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
    payload: ApprovalPayload = Body(default_factory=ApprovalPayload),
) -> dict[str, Any]:
    _validate_thread_id(thread_id)
    _cp, graph, bus = _runtime.get_graph()
    _bid_state, _next_nodes, status = _inspect_thread_state(graph, bus, thread_id)

    if status != "awaiting_approval":
        raise HTTPException(
            status_code=409,
            detail=f"Thread '{thread_id}' is not awaiting human approval (current status: '{status}').",
        )

    bus.set_running(thread_id, running=True, phase="approval")
    try:
        await asyncio.to_thread(
            graph.invoke,
            Command(resume=payload.model_dump()),
            _thread_config(thread_id),
        )
    except ValueError as exc:
        bus.set_running(thread_id, running=False)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        bus.set_running(thread_id, running=False, error=str(exc))
        raise
    else:
        bus.set_running(thread_id, running=False)

    return {
        "exports": {
            "xlsx": f"/api/rfp/export/{thread_id}/xlsx",
            "docx": f"/api/rfp/export/{thread_id}/docx",
        }
    }


@app.get("/api/rfp/export/{thread_id}/{format}")
async def download_export(thread_id: str, format: str) -> FileResponse:
    _validate_thread_id(thread_id)
    fmt = format.strip().lower()
    if fmt not in {"xlsx", "docx"}:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown export format '{format}'. Expected 'xlsx' or 'docx'.",
        )

    _cp, graph, bus = _runtime.get_graph()
    bid_state, _next_nodes, _status = _inspect_thread_state(graph, bus, thread_id)

    # Guardrail #4: strict 409 before human approval gate is completed.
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
