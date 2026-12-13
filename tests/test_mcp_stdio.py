"""Integration test spawning banking_rag_mcp.py over stdio with the MCP Python client."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from backend.graph.state import KBChunk

REPO_ROOT = Path(__file__).resolve().parent.parent
VENV_PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
MCP_SCRIPT = REPO_ROOT / "mcp_server" / "banking_rag_mcp.py"


def _decode_tool_content(result: Any) -> Any:
    """Decode FastMCP / MCPServer tool CallToolResult blocks across MCP SDK v1 and v2."""
    assert not getattr(result, "isError", False), f"MCP tool call returned error: {result}"

    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, list):
        return structured
    if isinstance(structured, dict):
        if "result" in structured:
            return structured["result"]
        return structured

    items: list[Any] = []
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text is not None and text.strip():
            items.append(json.loads(text))

    if len(items) == 1:
        return items[0]
    return items


@pytest.mark.integration
async def test_banking_rag_mcp_stdio_tools(tmp_path: Path) -> None:
    python_exe = str(VENV_PYTHON if VENV_PYTHON.is_file() else Path(sys.executable))
    assert MCP_SCRIPT.is_file(), f"MCP server script not found at {MCP_SCRIPT}"

    env = {
        **os.environ,
        "EMBEDDINGS": "hash",
        "QDRANT_PATH": str(tmp_path / "mcp_stdio_qdrant"),
        "KB_DIR": str(REPO_ROOT / "knowledge_base"),
        "COLLECTION_NAME": "bfsi_reference_arch",
    }

    server_params = StdioServerParameters(
        command=python_exe,
        args=[str(MCP_SCRIPT)],
        env=env,
        cwd=str(REPO_ROOT),
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            tools_resp = await session.list_tools()
            tool_names = {tool.name for tool in tools_resp.tools}
            assert "search_banking_kb" in tool_names
            assert "index_knowledge_base" in tool_names

            index_res = await session.call_tool("index_knowledge_base", {})
            counts = _decode_tool_content(index_res)
            assert isinstance(counts, dict)
            assert counts.get("chunks", 0) > 0

            search_res = await session.call_tool(
                "search_banking_kb",
                {"query": "pacs.008 MT103 ISO 20022 coexistence", "top_k": 4},
            )
            hits = _decode_tool_content(search_res)
            assert isinstance(hits, list) and len(hits) > 0

            validated = [KBChunk.model_validate(h) for h in hits]
            assert all(c.domain != "sample_rfp" for c in validated)
            assert any("iso20022_swift_standards.md" in c.source for c in validated)
