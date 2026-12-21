/**
 * Strict TypeScript mirror of `backend/graph/state.py` and `backend/contracts.md`.
 * Keep in sync with Phase 0 contracts; do not invent ungrounded fields.
 */

export const VENDORS = ['Finastra', 'Temenos', 'Finacle', 'AWS'] as const;
export type VendorName = (typeof VENDORS)[number];

export const FIT_SCORES = [
  'Out-of-Box',
  'Config',
  'Custom Build',
  'Needs SME',
] as const;
export type FitScore = (typeof FIT_SCORES)[number];

export const SEVERITIES = ['Critical', 'High', 'Medium', 'Low'] as const;
export type Severity = (typeof SEVERITIES)[number];

export interface Citation {
  req_id: string;
  page_ref: string;
}

export interface RfpChunk {
  chunk_id: string;
  text: string;
  page_ref: string;
  section?: string | null;
  is_table: boolean;
  table_rows?: Record<string, string>[] | null;
}

export interface RequirementItem {
  req_id: string;
  category: string;
  mandatory: boolean;
  summary: string;
  page_ref: string;
}

export interface KBChunk {
  chunk_id: string;
  source: string;
  domain: string;
  section: string;
  text: string;
  score: number;
}

export interface FitGapItem {
  citation: Citation;
  score: FitScore;
  confidence: number;
  vendor_notes: Record<string, string>;
  reference_chunk_ids: string[];
  rationale: string;
  architect_notes: string;
  human_edited: boolean;
}

export interface UserStory {
  story_id: string;
  title: string;
  story_points: number;
  citations: Citation[];
}

export interface Epic {
  epic_id: string;
  title: string;
  pi: number;
  citations: Citation[];
  stories: UserStory[];
}

export interface SafePlan {
  mermaid: string;
  epics: Epic[];
  total_story_points: number;
  estimated_sprints: number;
  assumptions: string[];
}

export interface RiskItem {
  risk_id: string;
  severity: Severity;
  category: string;
  description: string;
  mitigation: string;
  citations: Citation[];
}

export type GoNoGoDecision = 'BID' | 'BID_WITH_PARTNER' | 'NO_BID';
export type EffortTier = 'Small' | 'Medium' | 'Large' | 'Mega';
export type ClarificationPriority = 'Blocker' | 'High' | 'Medium';

export interface GoNoGoDimension {
  name: string;
  score: number;
  weight: number;
  rationale: string;
  evidence_refs: string[];
}

export interface GoNoGoAssessment {
  decision: GoNoGoDecision;
  composite_score: number;
  dimensions: GoNoGoDimension[];
  mandatory_blockers: string[];
  executive_rationale: string;
  estimated_effort_tier: EffortTier;
}

export interface ClarificationQuestion {
  q_id: string;
  req_id: string;
  page_ref: string;
  category: string;
  priority: ClarificationPriority;
  ambiguity_detected: string;
  proposed_question: string;
  impact_if_unanswered: string;
}

export interface FitGapEdit {
  req_id: string;
  score?: FitScore | null;
  architect_notes?: string | null;
}

export interface ApprovalPayload {
  fit_gap: FitGapEdit[];
  approver: string;
}

export interface RunRequest {
  sample: boolean;
  client_terms?: string[];
  stop_on_no_bid?: boolean;
}

export interface RunResponse {
  thread_id: string;
}

export type StepStatus =
  | 'started'
  | 'completed'
  | 'interrupted'
  | 'error'
  | 'export_ready'
  | 'halted_no_bid';

export interface StepEvent {
  thread_id: string;
  node: string;
  status: StepStatus;
  elapsed_ms: number;
  summary: Record<string, unknown>;
}

export interface TokenUsageSummary {
  prompt_tokens?: number;
  completion_tokens?: number;
  calls?: number;
  estimated_usd?: number;
  by_tier?: Record<
    string,
    { prompt_tokens: number; completion_tokens: number; calls: number }
  >;
}

export interface BidOpsState {
  thread_id: string;
  rfp_name: string;
  chunks: RfpChunk[];
  redaction_counts?: Record<string, number>;
  ingestion_warnings?: string[];
  token_usage?: TokenUsageSummary;
  requirements: RequirementItem[];
  go_no_go?: GoNoGoAssessment | null;
  clarification_questions?: ClarificationQuestion[];
  stop_on_no_bid?: boolean;
  fit_gap: FitGapItem[];
  kb_evidence: Record<string, KBChunk>;
  safe_plan: SafePlan | null;
  risks: RiskItem[];
  revision_count: number;
  max_revisions: number;
  traceability_flags: string[];
  human_approved: boolean;
  approver?: string | null;
  exports: Record<string, string>;
}

export type ThreadRunStatus =
  | 'running'
  | 'awaiting_approval'
  | 'completed'
  | 'error';

export type RunHistoryStatus =
  | 'running'
  | 'awaiting_approval'
  | 'approved'
  | 'exported'
  | 'error';

export interface StateResponse {
  state: BidOpsState;
  next: string[];
  status: ThreadRunStatus;
}

export interface ApproveResponse {
  thread_id?: string;
  forked_from?: string | null;
  exports: {
    xlsx?: string;
    docx?: string;
    [key: string]: string | undefined;
  };
}

export interface HealthResponse {
  status: string;
  public_demo_mode: boolean;
  seeded_demo_thread_id: string | null;
  mock_llm: boolean;
  kb_indexed?: number | null;
  checkpoint_db_ok?: boolean;
}

export interface ThreadSummary {
  thread_id: string;
  rfp_filename: string;
  status: RunHistoryStatus;
  requirement_count: number;
  critical_risk_count: number;
  estimated_usd: number;
  is_seeded_demo: boolean;
  go_no_go_decision?: GoNoGoDecision | null;
  clarification_count?: number;
  created_at: string;
  updated_at: string;
}

export const PIPELINE_STAGES = [
  'rfp_decomposer',
  'bid_qualifier',
  'fit_gap_agent',
  'safe_architect',
  'red_team_reviewer',
] as const;

export type PipelineNodeName = (typeof PIPELINE_STAGES)[number];

export interface CitationInspectionTarget {
  citation: Citation;
  highlightKbChunkId?: string;
}
