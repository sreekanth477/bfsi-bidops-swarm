# BidOps Swarm — Cross-Workstream Contracts

Source of truth for types: `backend/graph/state.py` (DO NOT edit without coordinator approval).
Run everything from the repo root: `d:\bfsi-bidops-swarm`. Python: `.venv\Scripts\python.exe` (3.11).
All packages are importable as `backend.*` and `mcp_server.*` (both have `__init__.py`).

## Environment variables
| Var | Default | Meaning |
|---|---|---|
| `MOCK_LLM` | `true` | Deterministic offline LLM (`backend.llm.MockLLM`) |
| `GEMINI_API_KEY` / `GEMINI_FAST_MODEL` / `GEMINI_REASONING_MODEL` | — | Real LLM tiers |
| `EMBEDDINGS` | `fastembed` | `fastembed` (BAAI/bge-small-en-v1.5, 384-d) or `hash` (offline, 384-d) |
| `QDRANT_PATH` | `./.qdrant_local` | Embedded Qdrant path; on lock -> in-memory fallback + reindex |
| `KB_DIR` | `./knowledge_base` | Markdown KB |
| `COLLECTION_NAME` | `bfsi_reference_arch` | |
| `KB_CLIENT` | `mcp` | `mcp` (stdio spawn of `mcp_server/banking_rag_mcp.py`) or `inprocess` (tests) |
| `CHECKPOINT_DB` | `./checkpoints/bidops.sqlite` | LangGraph SqliteSaver |
| `OUTPUT_DIR` | `./output` | Exports land in `OUTPUT_DIR/{thread_id}/` |
| `CLIENT_TERMS` | `` | Comma-separated client names to mask |
| `FIT_GAP_MIN_SCORE` | `0.0` | Below this top fused score (or no hits) -> `Needs SME` |

## Module signatures
### mcp_server (WS1)
```python
# mcp_server/kb_store.py
class KBStore:
    def __init__(self, path: str | None = None, kb_dir: str | None = None,
                 collection: str | None = None, embeddings: str | None = None) -> None: ...  # None -> env/defaults; path ":memory:" allowed
    def index(self) -> dict[str, int]: ...          # {"chunks": n, "<domain>": n, ...}; idempotent (uuid5 ids)
    def count(self) -> int: ...
    def search(self, query: str, domain_filter: str | None = None, top_k: int = 5) -> list[dict]: ...
        # each dict: {"chunk_id","source","domain","section","text","score"} (matches state.KBChunk)
    @property
    def in_memory_fallback(self) -> bool: ...
# mcp_server/banking_rag_mcp.py : FastMCP("banking-rag") tools search_banking_kb(query, domain_filter=None, top_k=5) -> list[dict]; index_knowledge_base() -> dict
```
KB domains (front matter `domain:`): `trade_finance`, `payments_standards`, `regulatory`, `open_banking`, `delivery`, `sample_rfp`.
The sample RFP (`sample_rfp`) must be EXCLUDED from vendor-capability search unless `domain_filter="sample_rfp"`.

### backend (WS2)
```python
# backend/masking.py
class MaskedText(str): ...                                   # only produced by scrub()
def scrub(text: str, client_terms: list[str] | None = None) -> MaskedText: ...
def mask_chunks(chunks: list[RfpChunk], client_terms: list[str] | None = None) -> list[RfpChunk]: ...
# placeholders: [CLIENT], [ACCOUNT], [IFSC], [PAN], [AADHAAR], [EMAIL], [PHONE], [PRICING TABLE REDACTED]

# backend/parser/docling_ingest.py
def ingest_document(path: Path, client_terms: list[str] | None = None) -> list[RfpChunk]: ...  # masked
SAMPLE_RFP_PATH: Path  # knowledge_base/sample_rfp_trade_modernization.md

# backend/llm.py
class LLMRouter:
    def generate(self, tier: Literal["fast","reasoning"], prompt: MaskedText,
                 schema: type[T], *, task: str) -> T: ...    # TypeError if prompt is not MaskedText
def get_llm() -> LLMRouter: ...                              # MockLLM-backed when MOCK_LLM=true

# backend/kb_client.py
class KBClient(Protocol):
    def search(self, query: str, domain_filter: str | None = None, top_k: int = 5) -> list[KBChunk]: ...
def get_kb_client() -> KBClient: ...                         # honours KB_CLIENT

# backend/traceability.py
def validate(state: BidOpsState) -> list[str]: ...           # human-readable flags

# backend/graph/nodes.py : node funcs (state: BidOpsState) -> dict  (partial updates)
#   rfp_decomposer, fit_gap_agent, safe_architect, red_team_reviewer, human_review, export
# backend/graph/workflow.py
def make_checkpointer(db_path: str | Path) -> SqliteSaver: ...
def build_graph(checkpointer=None, kb_client: KBClient | None = None, llm: LLMRouter | None = None,
                event_sink: Callable[[StepEvent], None] | None = None): ...  # compiled StateGraph
NODE_ORDER = ["rfp_decomposer", "fit_gap_agent", "safe_architect", "red_team_reviewer"]

# backend/exporters/rtm_excel.py
def write_rtm(state: BidOpsState, out: Path) -> Path: ...    # sheets: "RTM", "Risks", "Legend"
RTM_HEADERS = ["Req ID","Page Ref","Category","Mandatory","Requirement","Score","Confidence",
               "Vendor Notes","KB Evidence (chunk IDs)","Architect Notes","Traceability Flag"]
# backend/exporters/proposal_docx.py
def write_brief(state: BidOpsState, out: Path) -> Path: ...  # raises ValueError on placeholder tokens ({{, TODO, TBD)
BRIEF_SECTIONS = ["Executive Summary","Fit-Gap Summary","Build-vs-Buy Analysis",
                  "SAFe Delivery Plan","Red-Team Risk Register","Assumptions"]

# backend/main.py : app = FastAPI(...)
```
Graph invariants: thread config `{"configurable": {"thread_id": id}}`; `human_review` uses
`langgraph.types.interrupt(...)`; resume with `Command(resume=ApprovalPayload.model_dump())`.
Red-team routes back to `safe_architect` iff `state.has_critical_risk()` and `revision_count < max_revisions`
(revision_count incremented by red_team_reviewer each pass, so in MOCK mode safe_architect runs exactly twice).
MockLLM: first red-team pass yields 1 Critical (data residency); second pass none Critical.

## HTTP API (WS2 implements, WS3 consumes, WS4 tests)
| Method | Path | Request | Response |
|---|---|---|---|
| GET | `/api/health` | – | `{"status":"ok","mock_llm":bool}` |
| POST | `/api/rfp/run` | multipart `file` (+ optional form `client_terms` comma-sep) **or** JSON `RunRequest` `{"sample":true}` | `RunResponse {"thread_id"}` |
| GET | `/api/rfp/stream/{thread_id}` | – | SSE, `event: step`, `data: StepEvent JSON`; replays history; closes after `interrupted`, `export_ready` or `error` |
| GET | `/api/rfp/state/{thread_id}` | – | `{"state": BidOpsState, "next": [node names], "status": "running"|"awaiting_approval"|"completed"|"error"}` |
| POST | `/api/rfp/approve/{thread_id}` | `ApprovalPayload` | `{"exports": {"xlsx": url, "docx": url}}` (synchronous; 409 if not awaiting approval) |
| GET | `/api/rfp/export/{thread_id}/{format}` | format `xlsx`/`docx` | file download; 409 if not approved; 404 unknown |

SSE node names: the 4 agents + `human_review` (status `interrupted`) + `export` (status `export_ready`).
StepEvent.summary examples: decomposer `{"requirements":15}`, fit_gap `{"Out-of-Box":4,...}`, safe `{"epics":5,"story_points":210,"revision":1}`, red_team `{"critical":1,"high":2,"revision_count":1}`.
