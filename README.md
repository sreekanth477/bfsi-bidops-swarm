# BFSI BidOps Swarm

An end-to-end, local-first **4-Agent Banking RFP Accelerator** built with **FastAPI**, **LangGraph** (`SqliteSaver`), **Docling**, **Qdrant** (`banking-rag` FastMCP server), and a **React + TypeScript + Vite + Tailwind CSS** architect workbench.

BFSI BidOps Swarm ingests Trade Finance and Core Banking RFPs (`.md`, `.docx`, `.pdf`), scrubs client PII and commercial pricing tables locally before any model invocation, grounds vendor capability evaluations strictly against a curated BFSI reference knowledge base, generates a SAFe Program Increment (PI) delivery plan and Mermaid architecture diagram, critiques the proposal via an automated Red-Team loop (capped at 1 revision), **pauses at a durable Human-in-the-Loop (HITL) checkpoint** for architect sign-off, and exports a formatted `.xlsx` **Requirement Traceability Matrix (RTM)** and `.docx` **Executive Proposal Brief**.

When `MOCK_LLM=true` and `EMBEDDINGS=hash`, the entire stack runs **100% offline** with deterministic outputs.

---

## System Architecture

```mermaid
flowchart LR
  subgraph FE["Frontend Workbench (Vite + React + TS + Tailwind)"]
    UP["Upload RFP / Load Sample"] --> TRK["4-Stage SSE Pipeline Tracker"]
    TRK --> FG["Inline-Editable Fit-Gap Matrix + Citation Pills"]
    FG --> AP["Approve & Export Gate"]
    MM["Mermaid Architecture Preview + PI Backlog"]
    RR["Red-Team Risk Register"]
  end

  subgraph BE["Backend API & Swarm (FastAPI + LangGraph)"]
    RUN["POST /api/rfp/run"] --> ING["Docling Parser + PII/Pricing Scrubber"]
    ING --> G["LangGraph StateGraph (SqliteSaver)"]
    G -- "StepEvent replay & live stream" --> SSE["GET /api/rfp/stream/{thread_id}"]
    APR["POST /api/rfp/approve/{thread_id}"] -- "Command(resume=ApprovalPayload)" --> G
    G --> EXP["Exporters: openpyxl (.xlsx) + python-docx (.docx)"]
  end

  subgraph MCP["banking-rag MCP Server (FastMCP over stdio)"]
    TOOLS["search_banking_kb / index_knowledge_base"] --> Q[("Embedded Qdrant: Dense + Sparse IDF + RRF")]
    KB["knowledge_base/*.md"] --> Q
  end

  FE <--> BE
  G -- "MCP stdio / in-process client" --> TOOLS
```

### LangGraph Multi-Agent Workflow

```mermaid
stateDiagram-v2
  [*] --> rfp_decomposer
  rfp_decomposer --> fit_gap_agent
  fit_gap_agent --> safe_architect
  safe_architect --> red_team_reviewer
  red_team_reviewer --> safe_architect: Critical risk found and revision_count < 1
  red_team_reviewer --> human_review: No Critical risk or revision cap (1) reached
  human_review --> export: interrupt() resumed via architect approval + edits
  export --> [*]
```

| Stage | Node | Model Tier | Responsibility |
|---|---|---|---|
| **1** | `rfp_decomposer` | `fast` (Flash) | Extracts structured `RequirementItem` rows (`req_id`, `category`, `mandatory`, `summary`, `page_ref`) from Docling chunks. |
| **2** | `fit_gap_agent` | `reasoning` (Pro) | Queries `banking-rag` per requirement; assigns `Out-of-Box`, `Config`, `Custom Build`, or `Needs SME` strictly from retrieved `KBChunk`s. |
| **3** | `safe_architect` | `reasoning` (Pro) | Produces a Mermaid target-architecture diagram, cited SAFe PI Epics/User Stories, sprint estimates, and delivery assumptions. |
| **4** | `red_team_reviewer` | `reasoning` (Pro) | Audits regulatory coverage (RBI localization, KYC/AML, EDPMS), ISO 20022 mappings, UAT buffers, and citation traceability (`revision_count` capped at `1`). |
| **HITL** | `human_review` | Human Architect | Calls `langgraph.types.interrupt(...)` and persists thread state to SQLite until resumed with `ApprovalPayload` overrides. |
| **Out** | `export` | Deterministic | Generates `output/{thread_id}/rtm.xlsx` and `output/{thread_id}/proposal_brief.docx` with zero placeholder tokens. |

---

## Repository Structure

```text
bfsi-bidops-swarm/
├── .agents/
│   ├── plugins/bfsi-bidops/     # Workspace MCP plugin definition for banking-rag
│   └── rules/                   # Domain guardrails, backend/frontend standards, Red-Team checklist
├── backend/
│   ├── contracts.md             # Cross-workstream module signatures & HTTP API contract
│   ├── main.py                  # FastAPI server, SSE RunBus, approval & export endpoints
│   ├── masking.py               # MaskedText type, PII regex scrubber, commercial table redactor
│   ├── llm.py                   # Tiered Gemini router + deterministic offline MockLLM
│   ├── kb_client.py             # MCP stdio client & in-process test KB client
│   ├── traceability.py          # Requirement & KB chunk citation validator
│   ├── parser/
│   │   └── docling_ingest.py    # Local Docling PDF/DOCX/MD table & section parser
│   ├── graph/
│   │   ├── state.py             # Single source of truth Pydantic v2 models (BidOpsState)
│   │   ├── nodes.py             # 4 agent nodes + human_review interrupt + export node
│   │   └── workflow.py          # StateGraph builder & SqliteSaver checkpointer
│   └── exporters/
│       ├── rtm_excel.py         # Formatted .xlsx Requirement Traceability Matrix (RTM, Risks, Legend)
│       └── proposal_docx.py     # Executive Proposal Brief (.docx) with placeholder guard
├── knowledge_base/              # Curated BFSI markdown KB + synthetic 15-requirement sample RFP
├── mcp_server/
│   ├── kb_store.py              # Hybrid Qdrant store (dense + sparse BM25/IDF + RRF + lock fallback)
│   └── banking_rag_mcp.py       # FastMCP("banking-rag") stdio server
├── frontend/                    # React 18 + TypeScript + Vite + Tailwind v4 + Mermaid workbench
├── tests/                       # Pytest unit, API lifecycle, LangGraph restart, & MCP stdio tests
├── .env.example                 # Environment configuration template
├── pytest.ini                   # Pytest configuration & markers
└── requirements.txt             # Python 3.11+ dependencies
```

---

## Windows Setup (`.venv` + Frontend)

Run all backend and test commands from the repository root (`d:\bfsi-bidops-swarm`) in **Windows PowerShell**.

### 1. Create the Python 3.11 Virtual Environment

Using `py -3.11` (or `uv`'s CPython 3.11 interpreter if `py` is not on `PATH`):

```powershell
# Option A: Standard Python launcher
py -3.11 -m venv .venv

# Option B: Using uv-managed CPython 3.11 on Windows
& "$env:APPDATA\uv\python\cpython-3.11.15-windows-x86_64-none\python.exe" -m venv .venv
```

Install Python dependencies:

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

> **Note on Docling:** Markdown (`.md`) and Word (`.docx`) ingestion run completely offline out of the box. First-time `.pdf` ingestion downloads Docling layout models from Hugging Face if not cached locally.

### 2. Configure Environment Variables

Copy `.env.example` to `.env` (git-ignored):

```powershell
Copy-Item .env.example .env
```

### 3. Install Frontend Dependencies

```powershell
Push-Location frontend
npm install
Pop-Location
```

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `MOCK_LLM` | `true` | Use deterministic offline `MockLLM` (`true`) or live Gemini models (`false`). |
| `GEMINI_API_KEY` | *(empty)* | Google AI Studio API key (required only when `MOCK_LLM=false`). |
| `GEMINI_FAST_MODEL` | *(placeholder)* | Fast model ID for `rfp_decomposer` (e.g., current Gemini Flash model ID). |
| `GEMINI_REASONING_MODEL` | *(placeholder)* | Reasoning model ID for `fit_gap_agent`, `safe_architect`, and `red_team_reviewer` (e.g., current Gemini Pro model ID). |
| `EMBEDDINGS` | `fastembed` | `fastembed` (`BAAI/bge-small-en-v1.5`, 384-d) or `hash` (deterministic offline 384-d hashing embedder). |
| `QDRANT_PATH` | `./.qdrant_local` | Local embedded Qdrant directory (or `:memory:`). Automatically falls back to in-memory + re-index if locked by another process. |
| `KB_DIR` | `./knowledge_base` | Directory containing curated BFSI reference Markdown files. |
| `COLLECTION_NAME` | `bfsi_reference_arch` | Qdrant collection name for hybrid dense + sparse retrieval. |
| `KB_CLIENT` | `mcp` | `mcp` (spawns `mcp_server/banking_rag_mcp.py` over stdio) or `inprocess` (direct `KBStore` for fast unit tests). |
| `FIT_GAP_MIN_SCORE` | `0.0` | Minimum top RRF score required to ground a vendor claim; below this (or zero hits) forces `Needs SME`. |
| `CHECKPOINT_DB` | `./checkpoints/bidops.sqlite` | SQLite file backing LangGraph's `SqliteSaver` so paused HITL threads survive restarts. |
| `OUTPUT_DIR` | `./output` | Root directory for generated deliverables (`{OUTPUT_DIR}/{thread_id}/`). Git-ignored. |
| `CLIENT_TERMS` | *(empty)* | Comma-separated client names/aliases scrubbed case-insensitively to `[CLIENT]` prior to LLM calls. |

---

## Running Backend & Frontend

Open two PowerShell terminals at `d:\bfsi-bidops-swarm`:

### Terminal 1 — FastAPI Backend (`http://localhost:8000`)

```powershell
$env:MOCK_LLM = "true"
$env:EMBEDDINGS = "hash"   # omit or set to "fastembed" if BAAI/bge-small-en-v1.5 is cached
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

### Terminal 2 — React Workbench (`http://localhost:5173`)

```powershell
Set-Location frontend
npm run dev
```

Open **http://localhost:5173** in your browser:
1. Click **Load Sample Trade Finance RFP** (or drag-and-drop a `.md`/`.docx`/`.pdf` RFP).
2. Watch the **4-Stage Pipeline Tracker** stream progress over SSE (including the Red-Team -> SAFe Architect revision pass).
3. Inspect clickable `req_id · p.N` citation pills, edit any Fit-Gap **Score** or **Architect Notes**, and review the **Mermaid Architecture** + **PI Backlog** + **Red-Team Risk Register**.
4. Click **Approve & Export** to resume the paused LangGraph thread and download the `.xlsx` RTM and `.docx` Executive Brief.

### HTTP API Summary

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/health` | Health & mode probe (`{"status": "ok", "mock_llm": true}`). |
| `POST` | `/api/rfp/run` | Start run via JSON `{"sample": true}` or `multipart/form-data` `file` (+ optional `client_terms`). Returns `{"thread_id"}`. |
| `GET` | `/api/rfp/stream/{thread_id}` | SSE stream (`event: step`) replaying past `StepEvent`s and closing on `interrupted`, `export_ready`, or `error`. |
| `GET` | `/api/rfp/state/{thread_id}` | Current `BidOpsState`, pending `next` nodes, and status (`running`, `awaiting_approval`, `completed`, `error`). |
| `POST` | `/api/rfp/approve/{thread_id}` | Submits `ApprovalPayload` edits, resumes `human_review`, runs `export`, and returns download URLs. |
| `GET` | `/api/rfp/export/{thread_id}/{format}` | Downloads `xlsx` or `docx` (`409 Conflict` if called before human approval; `404` if thread unknown). |

---

## Guardrail Enforcement Map

Every rule in `.agents/rules/bfsi-domain-guardrails.md` and `.agents/rules/red-team-audit-checklist.md` is enforced in code and verified by automated tests:

| Guardrail | Technical Enforcement | Verified By |
|---|---|---|
| **#1 Strict Requirement Traceability** | `Citation(req_id, page_ref)` regex & non-empty validation on every `FitGapItem`, `Epic`, `UserStory`, and `RiskItem`; `backend.traceability.validate()` flags unknown `req_id`s, mismatched `page_ref`s, and unindexed KB chunks. | `tests/test_schemas.py`, `tests/test_traceability.py` |
| **#2 No Hallucinated Vendor Capabilities** | `FitGapItem` Pydantic `@model_validator` rejects any score other than `Needs SME` without `>=1` `reference_chunk_ids`; `fit_gap_agent` restricts `reference_chunk_ids` to retrieved chunks from `banking-rag` and excludes `sample_rfp` from default search. | `tests/test_schemas.py`, `tests/test_kb_store.py`, `tests/test_graph_mock.py` |
| **#3 PII & Client Confidentiality** | `backend.masking.scrub()` masks client terms, account numbers, IFSC, PAN, Aadhaar, emails, and phones, and `mask_chunks()` redacts commercial pricing tables (`[PRICING TABLE REDACTED]`). `LLMRouter.generate()` raises `TypeError` at runtime if passed a raw `str` instead of `MaskedText`. `data/private/`, `output/`, `checkpoints/`, and `.env` are git-ignored. | `tests/test_masking.py`, `tests/test_docling_ingest.py` |
| **#4 Human-in-the-Loop Gate** | `human_review` pauses execution via `langgraph.types.interrupt(...)` backed by `SqliteSaver`; `GET /api/rfp/export/{id}/{fmt}` returns `409 Conflict` until human approval completes; `.docx` exporter raises `ValueError` on `{{`, `TODO`, or `TBD` placeholder tokens. | `tests/test_graph_mock.py`, `tests/test_api.py`, `tests/test_exporters.py` |
| **#5 Tiered Model Economics** | `LLMRouter` maps `rfp_decomposer` to the `fast` tier (Gemini Flash) and `fit_gap_agent`, `safe_architect`, and `red_team_reviewer` to the `reasoning` tier (Gemini Pro), with `max_revisions = 1` preventing runaway loops. | `tests/test_graph_mock.py` |

---

## Activating the `bfsi-bidops` MCP Plugin

The repository ships a workspace plugin at `.agents/plugins/bfsi-bidops/` (`plugin.json` and `mcp_config.json`) exposing the `banking-rag` FastMCP server directly to Antigravity chat sessions.

1. Ensure `.venv` is installed (`d:\bfsi-bidops-swarm\.venv\Scripts\python.exe`).
2. Open the **Plugins Manager** in Antigravity (or edit `.agents/plugins/bfsi-bidops/plugin.json` to set `"disabled": false`) and enable **`bfsi-bidops`**.
3. Once enabled, two MCP tools are available in chat:
   - `index_knowledge_base()` — indexes `knowledge_base/*.md` into Qdrant with deterministic `uuid5` chunk IDs.
   - `search_banking_kb(query, domain_filter=None, top_k=5)` — runs hybrid dense + sparse IDF Reciprocal Rank Fusion (RRF) search across `trade_finance`, `payments_standards`, `regulatory`, `open_banking`, and `delivery`.

> **Concurrent Qdrant Lock Safety:** Embedded Qdrant locks `./.qdrant_local` to a single OS process. If the IDE plugin holds `./.qdrant_local` while the backend spawns its own `banking-rag` subprocess (or vice versa), `KBStore` automatically catches the lock error, falls back to an `:memory:` Qdrant instance (`in_memory_fallback == True`), and re-indexes `knowledge_base/` in ~1 second so both processes operate concurrently with identical retrieval results.

---

## Running Tests

All tests run offline (`tests/conftest.py` sets `MOCK_LLM=true`, `EMBEDDINGS=hash`, `KB_CLIENT=inprocess`, `QDRANT_PATH=:memory:`, and isolated `tmp_path` directories for SQLite checkpoints and exports):

```powershell
# Run the full test suite (unit + LangGraph HITL + FastAPI + MCP stdio integration)
.\.venv\Scripts\python.exe -m pytest -q

# Run fast unit & API tests only (skip subprocess MCP stdio test)
.\.venv\Scripts\python.exe -m pytest -q -m "not integration"

# Run only the MCP stdio integration test
.\.venv\Scripts\python.exe -m pytest -q -m integration

# Type-check and build the frontend workbench
Push-Location frontend
npm run build
Pop-Location
```
