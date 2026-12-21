"""Shared, typed contracts for the BFSI BidOps Swarm.

All LangGraph state, API payloads, and structured LLM outputs are Pydantic v2 models.
This module is the single source of truth -- workstreams must not redefine these types.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

REQ_ID_PATTERN = r"^[A-Z]{2,5}-\d{2,4}$"

VENDORS: tuple[str, ...] = ("Finastra", "Temenos", "Finacle", "AWS")


class FitScore(StrEnum):
    OUT_OF_BOX = "Out-of-Box"
    CONFIG = "Config"
    CUSTOM_BUILD = "Custom Build"
    NEEDS_SME = "Needs SME"  # == "Needs SME Verification" (no grounded KB evidence)


class Severity(StrEnum):
    CRITICAL = "Critical"
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class Citation(BaseModel):
    """Traceability anchor back to the parsed RFP (Guardrail #1)."""

    model_config = ConfigDict(frozen=True)

    req_id: str = Field(pattern=REQ_ID_PATTERN)
    page_ref: str = Field(min_length=1)


# --------------------------------------------------------------------------- ingestion


class RfpChunk(BaseModel):
    chunk_id: str
    text: str
    page_ref: str = Field(min_length=1)
    section: str | None = None
    is_table: bool = False
    table_rows: list[dict[str, str]] | None = None


# --------------------------------------------------------------------------- agents


class RequirementItem(BaseModel):
    req_id: str = Field(pattern=REQ_ID_PATTERN)
    category: str
    mandatory: bool
    summary: str = Field(min_length=1)
    page_ref: str = Field(min_length=1)

    @property
    def citation(self) -> Citation:
        return Citation(req_id=self.req_id, page_ref=self.page_ref)


class RequirementList(BaseModel):
    """Structured LLM output for rfp_decomposer."""

    requirements: list[RequirementItem]


class KBChunk(BaseModel):
    """A chunk retrieved from the banking-rag MCP server."""

    chunk_id: str
    source: str
    domain: str
    section: str = ""
    text: str
    score: float


class FitGapItem(BaseModel):
    citation: Citation
    score: FitScore
    confidence: float = Field(ge=0.0, le=1.0)
    vendor_notes: dict[str, str] = Field(default_factory=dict)
    reference_chunk_ids: list[str] = Field(default_factory=list)
    rationale: str = Field(min_length=1)
    architect_notes: str = ""
    human_edited: bool = False

    @model_validator(mode="after")
    def _grounded(self) -> "FitGapItem":
        # Guardrail #2: any score other than Needs SME must be grounded in KB evidence.
        if self.score is not FitScore.NEEDS_SME and not self.reference_chunk_ids:
            raise ValueError(
                f"{self.citation.req_id}: score '{self.score}' requires >=1 reference_chunk_id; "
                "use 'Needs SME' when no KB chunk supports the claim"
            )
        return self


class FitGapAssessment(BaseModel):
    """Structured LLM output for a single requirement in fit_gap_agent."""

    score: FitScore
    confidence: float = Field(ge=0.0, le=1.0)
    vendor_notes: dict[str, str] = Field(default_factory=dict)
    reference_chunk_ids: list[str] = Field(default_factory=list)
    rationale: str


class UserStory(BaseModel):
    story_id: str
    title: str
    story_points: int = Field(ge=0)
    citations: list[Citation] = Field(min_length=1)


class Epic(BaseModel):
    epic_id: str
    title: str
    pi: int = Field(ge=1)
    citations: list[Citation] = Field(min_length=1)
    stories: list[UserStory] = Field(default_factory=list)

    @property
    def story_points(self) -> int:
        return sum(s.story_points for s in self.stories)


class SafePlan(BaseModel):
    mermaid: str = Field(min_length=1)
    epics: list[Epic] = Field(min_length=1)
    total_story_points: int = Field(ge=0)
    estimated_sprints: int = Field(ge=0)
    assumptions: list[str] = Field(default_factory=list)


class RiskItem(BaseModel):
    risk_id: str
    severity: Severity
    category: str
    description: str
    mitigation: str
    citations: list[Citation] = Field(min_length=1)


class RedTeamReport(BaseModel):
    """Structured LLM output for red_team_reviewer."""

    risks: list[RiskItem]


# --------------------------------------------------------------------------- Go / No-Go & Pre-Bid Clarifications


GoNoGoDecision = Literal["BID", "BID_WITH_PARTNER", "NO_BID"]
EffortTier = Literal["Small", "Medium", "Large", "Mega"]
ClarificationPriority = Literal["Blocker", "High", "Medium"]

GONOGO_DIMENSION_WEIGHTS: tuple[tuple[str, float], ...] = (
    ("Domain Fit", 0.25),
    ("Regulatory Feasibility", 0.25),
    ("COTS Coverage", 0.20),
    ("Timeline Realism", 0.15),
    ("Delivery Risk", 0.15),
)


class GoNoGoDimension(BaseModel):
    name: str = Field(min_length=1)
    score: int = Field(ge=0, le=100)
    weight: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)


class GoNoGoAssessment(BaseModel):
    decision: GoNoGoDecision
    composite_score: float = Field(ge=0.0, le=100.0)
    dimensions: list[GoNoGoDimension] = Field(min_length=1)
    mandatory_blockers: list[str] = Field(default_factory=list)
    executive_rationale: str = Field(min_length=1)
    estimated_effort_tier: EffortTier


class ClarificationQuestion(BaseModel):
    q_id: str = Field(min_length=1)
    req_id: str = Field(pattern=REQ_ID_PATTERN)
    page_ref: str = Field(min_length=1)
    category: str = Field(min_length=1)
    priority: ClarificationPriority
    ambiguity_detected: str = Field(min_length=1)
    proposed_question: str = Field(min_length=1)
    impact_if_unanswered: str = Field(min_length=1)

    @property
    def citation(self) -> Citation:
        return Citation(req_id=self.req_id, page_ref=self.page_ref)


class BidQualificationOutput(BaseModel):
    """Structured LLM output for Node 0 (`bid_qualifier`)."""

    go_no_go: GoNoGoAssessment
    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list)


# --------------------------------------------------------------------------- HITL / API


class FitGapEdit(BaseModel):
    req_id: str = Field(pattern=REQ_ID_PATTERN)
    score: FitScore | None = None
    architect_notes: str | None = None


class ApprovalPayload(BaseModel):
    fit_gap: list[FitGapEdit] = Field(default_factory=list)
    approver: str = "architect"


class RunRequest(BaseModel):
    sample: bool = False
    client_terms: list[str] = Field(default_factory=list)
    stop_on_no_bid: bool = False


class RunResponse(BaseModel):
    thread_id: str


StepStatus = Literal[
    "started",
    "completed",
    "interrupted",
    "error",
    "export_ready",
    "halted_no_bid",
]


class StepEvent(BaseModel):
    """SSE payload for GET /api/rfp/stream/{thread_id}."""

    thread_id: str
    node: str
    status: StepStatus
    elapsed_ms: int = Field(ge=0)
    summary: dict[str, Any] = Field(default_factory=dict)


# --------------------------------------------------------------------------- graph state


class BidOpsState(BaseModel):
    thread_id: str
    rfp_name: str
    chunks: list[RfpChunk] = Field(default_factory=list)
    redaction_counts: dict[str, int] = Field(default_factory=dict)
    ingestion_warnings: list[str] = Field(default_factory=list)
    token_usage: dict[str, Any] = Field(default_factory=dict)
    requirements: list[RequirementItem] = Field(default_factory=list)
    go_no_go: GoNoGoAssessment | None = None
    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list)
    stop_on_no_bid: bool = False
    fit_gap: list[FitGapItem] = Field(default_factory=list)
    kb_evidence: dict[str, KBChunk] = Field(default_factory=dict)  # chunk_id -> chunk
    safe_plan: SafePlan | None = None
    risks: list[RiskItem] = Field(default_factory=list)
    revision_count: int = 0
    max_revisions: int = 1
    traceability_flags: list[str] = Field(default_factory=list)
    human_approved: bool = False
    approver: str | None = None
    exports: dict[str, str] = Field(default_factory=dict)  # "xlsx"/"docx" -> path

    def requirement_index(self) -> dict[str, RequirementItem]:
        return {r.req_id: r for r in self.requirements}

    def has_critical_risk(self) -> bool:
        return any(r.severity is Severity.CRITICAL for r in self.risks)
