---
trigger: glob
globs: "backend/**/*.py, mcp_server/**/*.py"
description: "Python, FastAPI, Docling, Qdrant, and LangGraph implementation standards."
---
# Backend & Multi-Agent Standards

- **Python & Typing:** Target Python 3.11+ with strict type hints and Pydantic v2 (`BaseModel`) for all LangGraph state objects, API payloads, and structured LLM outputs.
- **Document Parsing:** Default to local `docling` for PDF/DOCX ingestion so tables, merged headers, and page numbers remain intact without data leaving the local machine.
- **LangGraph Architecture:**
  - Use a typed `BidOpsState` in `backend/graph/state.py`.
  - Persist graph state with `SqliteSaver` so interrupted runs survive restarts.
  - Cap the `red_team -> safe_architect` revision loop at `max_revisions = 1` to prevent infinite cycles and runaway token spend.
- **Streaming API:** Expose graph progress via FastAPI Server-Sent Events (SSE) emitting node name, status, elapsed time, and structured step summaries.
- **Exporters:** Generate clean, formatted `.xlsx` Requirement Traceability Matrices (`openpyxl`) and `.docx` Executive Proposal Briefs (`python-docx`) with explicit citation columns.
- **Tests:** Include `pytest` unit tests for Pydantic schema validation, Docling table parsing, and mock-LLM graph transitions.
