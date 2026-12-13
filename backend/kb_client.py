"""Knowledge-base client adapters for the `banking-rag` MCP server (Guardrail #2).

- `McpKBClient`: spawns `mcp_server/banking_rag_mcp.py` over stdio on a dedicated background
  asyncio loop thread and invokes `search_banking_kb`.
- `InProcessKBClient`: wraps `mcp_server.kb_store.KBStore` directly for fast in-process tests.
- `get_kb_client()`: selects client based on `KB_CLIENT` (`mcp` default, or `inprocess`).
"""

from __future__ import annotations

import asyncio
import atexit
from concurrent.futures import Future
import json
import os
from pathlib import Path
import sys
import threading
from typing import Any, Protocol, runtime_checkable

from backend.graph.state import KBChunk

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
MCP_SERVER_SCRIPT: Path = REPO_ROOT / "mcp_server" / "banking_rag_mcp.py"


@runtime_checkable
class KBClient(Protocol):
    def search(
        self,
        query: str,
        domain_filter: str | None = None,
        top_k: int = 5,
    ) -> list[KBChunk]: ...


def _parse_mcp_tool_chunks(result: Any) -> list[KBChunk]:
    """Parse FastMCP `CallToolResult` into validated `KBChunk` objects across MCP SDK versions."""
    if getattr(result, "isError", False):
        texts = [getattr(c, "text", "") for c in getattr(result, "content", [])]
        raise RuntimeError(f"banking-rag MCP tool returned error: {' '.join(texts)}")

    raw_items: list[dict[str, Any]] = []

    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, list):
        raw_items.extend(x for x in structured if isinstance(x, dict))
    elif isinstance(structured, dict):
        inner = structured.get("result")
        if isinstance(inner, list):
            raw_items.extend(x for x in inner if isinstance(x, dict))
        elif "chunk_id" in structured:
            raw_items.append(structured)

    if not raw_items:
        for block in getattr(result, "content", []) or []:
            txt = getattr(block, "text", None)
            if not txt or not txt.strip():
                continue
            parsed = json.loads(txt)
            if isinstance(parsed, list):
                raw_items.extend(x for x in parsed if isinstance(x, dict))
            elif isinstance(parsed, dict):
                if isinstance(parsed.get("result"), list):
                    raw_items.extend(x for x in parsed["result"] if isinstance(x, dict))
                elif "chunk_id" in parsed:
                    raw_items.append(parsed)

    return [KBChunk.model_validate(item) for item in raw_items]


class McpKBClient:
    """Synchronous `KBClient` backed by a persistent MCP stdio session to `banking_rag_mcp.py`."""

    def __init__(
        self,
        server_script: Path | None = None,
        startup_timeout: float = 60.0,
        call_timeout: float = 30.0,
    ) -> None:
        self._server_script = Path(server_script or MCP_SERVER_SCRIPT)
        self._startup_timeout = startup_timeout
        self._call_timeout = call_timeout
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._session: Any = None
        self._stop_event: asyncio.Event | None = None
        self._lifecycle_future: Future[None] | None = None
        self._closed = False
        atexit.register(self.close)

    def _ensure_session(self) -> tuple[asyncio.AbstractEventLoop, Any]:
        if self._session is not None and self._loop is not None and not self._closed:
            return self._loop, self._session

        if not self._server_script.is_file():
            raise FileNotFoundError(f"MCP server script not found: {self._server_script}")

        loop = asyncio.new_event_loop()
        ready_fut: Future[Any] = Future()

        def _run_loop() -> None:
            asyncio.set_event_loop(loop)
            loop.run_forever()

        thread = threading.Thread(
            target=_run_loop,
            name="bidops-mcp-kb-client",
            daemon=True,
        )
        thread.start()

        env = dict(os.environ)
        existing_pp = env.get("PYTHONPATH", "")
        repo_str = str(REPO_ROOT)
        env["PYTHONPATH"] = (
            f"{repo_str}{os.pathsep}{existing_pp}" if existing_pp else repo_str
        )

        async def _session_lifecycle() -> None:
            from mcp import ClientSession
            from mcp.client.stdio import StdioServerParameters, stdio_client

            stop_ev = asyncio.Event()
            self._stop_event = stop_ev
            params = StdioServerParameters(
                command=sys.executable,
                args=[str(self._server_script)],
                env=env,
                cwd=repo_str,
            )
            try:
                async with stdio_client(params) as (read_stream, write_stream):
                    async with ClientSession(read_stream, write_stream) as session:
                        await session.initialize()
                        if not ready_fut.done():
                            ready_fut.set_result(session)
                        await stop_ev.wait()
            except BaseException as exc:
                if not ready_fut.done():
                    ready_fut.set_exception(exc)

        self._lifecycle_future = asyncio.run_coroutine_threadsafe(_session_lifecycle(), loop)
        try:
            session = ready_fut.result(timeout=self._startup_timeout)
        except Exception:
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=2.0)
            raise

        self._loop = loop
        self._thread = thread
        self._session = session
        self._closed = False
        return loop, session

    def search(
        self,
        query: str,
        domain_filter: str | None = None,
        top_k: int = 5,
    ) -> list[KBChunk]:
        with self._lock:
            loop, session = self._ensure_session()
            args: dict[str, Any] = {"query": query, "top_k": top_k}
            if domain_filter is not None:
                args["domain_filter"] = domain_filter

            async def _invoke() -> Any:
                return await session.call_tool("search_banking_kb", arguments=args)

            fut = asyncio.run_coroutine_threadsafe(_invoke(), loop)
            result = fut.result(timeout=self._call_timeout)
            return _parse_mcp_tool_chunks(result)

    def close(self) -> None:
        with self._lock:
            if self._closed or self._loop is None:
                return
            self._closed = True
            loop = self._loop
            stop_ev = self._stop_event
            life_fut = self._lifecycle_future

            if stop_ev is not None and loop.is_running():
                loop.call_soon_threadsafe(stop_ev.set)
                if life_fut is not None:
                    try:
                        life_fut.result(timeout=5.0)
                    except Exception:
                        pass
            if loop.is_running():
                loop.call_soon_threadsafe(loop.stop)
            if self._thread is not None:
                self._thread.join(timeout=2.0)

            self._session = None
            self._loop = None
            self._thread = None


class InProcessKBClient:
    """Direct in-process wrapper over `mcp_server.kb_store.KBStore` (used when `KB_CLIENT=inprocess`)."""

    def __init__(
        self,
        store: Any | None = None,
        *,
        path: str | None = None,
        kb_dir: str | None = None,
        collection: str | None = None,
        embeddings: str | None = None,
    ) -> None:
        self._store = store
        self._init_kwargs = {
            "path": path,
            "kb_dir": kb_dir,
            "collection": collection,
            "embeddings": embeddings,
        }
        self._lock = threading.Lock()

    def _get_store(self) -> Any:
        if self._store is None:
            from mcp_server.kb_store import KBStore

            store = KBStore(**self._init_kwargs)
            if store.count() == 0:
                store.index()
            self._store = store
        return self._store

    def count(self) -> int:
        with self._lock:
            return int(self._get_store().count())

    def search(
        self,
        query: str,
        domain_filter: str | None = None,
        top_k: int = 5,
    ) -> list[KBChunk]:
        with self._lock:
            store = self._get_store()
            hits = store.search(query=query, domain_filter=domain_filter, top_k=top_k)
            return [KBChunk.model_validate(item) for item in hits]


_CLIENT_CACHE_LOCK = threading.Lock()
_CLIENT_CACHE: dict[tuple[str, str, str, str, str], KBClient] = {}


def _current_env_key() -> tuple[str, str, str, str, str]:
    return (
        os.getenv("KB_CLIENT", "mcp").strip().lower(),
        os.getenv("QDRANT_PATH", "./.qdrant_local"),
        os.getenv("KB_DIR", "./knowledge_base"),
        os.getenv("COLLECTION_NAME", "bfsi_reference_arch"),
        os.getenv("EMBEDDINGS", "fastembed"),
    )


def get_kb_client() -> KBClient:
    """Return a cached `KBClient` matching current `KB_CLIENT` and Qdrant/KB env settings."""
    key = _current_env_key()
    mode = key[0]
    with _CLIENT_CACHE_LOCK:
        cached = _CLIENT_CACHE.get(key)
        if cached is not None:
            return cached
        if mode == "inprocess":
            client: KBClient = InProcessKBClient()
        elif mode == "mcp":
            client = McpKBClient()
        else:
            raise ValueError(f"Unsupported KB_CLIENT='{mode}'. Expected 'mcp' or 'inprocess'.")
        _CLIENT_CACHE[key] = client
        return client
