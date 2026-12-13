"""FastMCP stdio server exposing the ``banking-rag`` hybrid knowledge base tools.

Runnable both as a script (``python mcp_server/banking_rag_mcp.py``) and as a module
(``python -m mcp_server.banking_rag_mcp``). Logs strictly to stderr so stdout remains
reserved for the MCP JSON-RPC stdio transport.
"""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Configure stderr-only logging before importing third-party libraries.
logging.basicConfig(
    level=logging.WARNING,
    stream=sys.stderr,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("banking-rag")

try:
    from mcp.server.fastmcp import FastMCP  # type: ignore[import-not-found]
except ModuleNotFoundError:  # mcp >= 2.0 renamed FastMCP -> MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP  # noqa: E402

from mcp_server.kb_store import KBStore  # noqa: E402

mcp = FastMCP("banking-rag")

_STORE_LOCK = threading.Lock()
_STORE: KBStore | None = None


def _get_store() -> KBStore:
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            _STORE = KBStore()
        return _STORE


@mcp.tool()
def search_banking_kb(
    query: str,
    domain_filter: str | None = None,
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """Hybrid (dense + BM25 sparse RRF) search over the BFSI reference knowledge base.

    Args:
        query: Natural-language or keyword query (e.g., "pacs.008 customer credit transfer",
            "RBI EDPMS reporting", "Finastra LC lifecycle").
        domain_filter: Optional domain filter ("trade_finance", "payments_standards",
            "regulatory", "open_banking", "delivery", or "sample_rfp"). When omitted,
            "sample_rfp" chunks are excluded automatically.
        top_k: Maximum number of fused chunks to return (default 5).

    Returns:
        List of dicts with keys: chunk_id, source, domain, section, text, score.
    """
    return _get_store().search(query=query, domain_filter=domain_filter, top_k=top_k)


@mcp.tool()
def index_knowledge_base() -> dict[str, int]:
    """(Re)index ``knowledge_base/*.md`` into Qdrant and return chunk counts per domain."""
    return _get_store().index()


if __name__ == "__main__":
    mcp.run()
