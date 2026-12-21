"""LangGraph agent & checkpoint node implementations for the BFSI BidOps Swarm.

Node functions accept `BidOpsState` and return partial state update dicts:
- `rfp_decomposer` (fast tier)
- `fit_gap_agent` (reasoning tier + `banking-rag` KB retrieval grounding)
- `safe_architect` (reasoning tier + revision remediation)
- `red_team_reviewer` (reasoning tier + BFSI rule audit + traceability validation)
- `human_review` (LangGraph `interrupt()` HITL gate)
- `export` (`.xlsx` RTM + `.docx` Executive Brief generation)
"""

from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable

from langgraph.errors import GraphInterrupt
from langgraph.types import interrupt

from backend import traceability
from backend.exporters.clarifications_excel import write_clarifications
from backend.exporters.proposal_docx import write_brief
from backend.exporters.rtm_excel import write_rtm
from backend.graph.state import (
    ApprovalPayload,
    BidOpsState,
    BidQualificationOutput,
    Citation,
    ClarificationQuestion,
    Epic,
    FitGapAssessment,
    FitGapItem,
    FitScore,
    GoNoGoDimension,
    KBChunk,
    REQ_ID_PATTERN,
    RedTeamReport,
    RequirementItem,
    RequirementList,
    RfpChunk,
    SafePlan,
    Severity,
    StepEvent,
    UserStory,
    VENDORS,
)
from backend.kb_client import KBClient, get_kb_client
from backend.llm import LLMRouter, get_llm, snapshot_usage, start_usage_tracking
from backend.masking import scrub

EventSink = Callable[[StepEvent], None]

_REQ_ID_RE = re.compile(REQ_ID_PATTERN)
_REQ_ID_COLS = {"req id", "req_id", "requirement id", "id", "req no", "ref", "code"}
_CATEGORY_COLS = {"category", "domain", "module", "area", "group", "workstream", "functional area"}
_MANDATORY_COLS = {"mandatory", "must", "priority", "criticality", "type", "m/o"}
_SUMMARY_COLS = {
    "requirement",
    "description",
    "summary",
    "specification",
    "requirement description",
    "details",
}
_PAGE_COLS = {"page", "page ref", "page_ref", "page no", "page number", "pg"}


def _coerce_state(state: BidOpsState | dict[str, Any]) -> BidOpsState:
    return state if isinstance(state, BidOpsState) else BidOpsState.model_validate(state)


def _elapsed_ms(t0: float) -> int:
    return max(0, int((time.perf_counter() - t0) * 1000))


def _emit(sink: EventSink | None, event: StepEvent) -> None:
    if sink is not None:
        sink(event)


def _merge_token_usage(existing: dict[str, Any], delta: dict[str, Any]) -> dict[str, Any]:
    if not delta:
        return dict(existing)
    merged: dict[str, Any] = {
        "prompt_tokens": int(existing.get("prompt_tokens", 0)) + int(delta.get("prompt_tokens", 0)),
        "completion_tokens": int(existing.get("completion_tokens", 0)) + int(delta.get("completion_tokens", 0)),
        "calls": int(existing.get("calls", 0)) + int(delta.get("calls", 0)),
        "estimated_usd": round(float(existing.get("estimated_usd", 0.0)) + float(delta.get("estimated_usd", 0.0)), 6),
        "by_tier": {},
    }
    prev_tiers = existing.get("by_tier") or {}
    new_tiers = delta.get("by_tier") or {}
    for tier_name in set(prev_tiers) | set(new_tiers):
        pt = prev_tiers.get(tier_name, {})
        nt = new_tiers.get(tier_name, {})
        merged["by_tier"][tier_name] = {
            "prompt_tokens": int(pt.get("prompt_tokens", 0)) + int(nt.get("prompt_tokens", 0)),
            "completion_tokens": int(pt.get("completion_tokens", 0)) + int(nt.get("completion_tokens", 0)),
            "calls": int(pt.get("calls", 0)) + int(nt.get("calls", 0)),
        }
    return merged


def _norm_col(col: str) -> str:
    leaf = col.split("/")[-1].strip().lower()
    return re.sub(r"[\s._-]+", " ", leaf).strip()


def _parse_mandatory(val: str | None, summary: str) -> bool:
    if val is None or not val.strip():
        low = summary.lower()
        return any(w in low for w in ("must", "shall", "mandatory", "required"))
    v = val.strip().lower()
    if v in {"yes", "y", "true", "1", "m", "mandatory", "must", "must have", "required"}:
        return True
    if v in {"no", "n", "false", "0", "o", "optional", "desirable", "should", "nice to have"}:
        return False
    return "yes" in v or "mand" in v or "must" in v


def _extract_table_requirements(chunks: list[RfpChunk]) -> list[RequirementItem]:
    """Deterministically map structured RFP requirement tables before LLM refinement."""
    extracted: list[RequirementItem] = []
    seen_ids: set[str] = set()

    for chunk in chunks:
        rows = list(chunk.table_rows or [])
        if not rows and "|" in chunk.text:
            # Parse inline markdown pipe-table if chunk wasn't pre-populated with table_rows.
            pipe_lines = [
                ln.strip()
                for ln in chunk.text.splitlines()
                if ln.strip().startswith("|") and ln.strip().endswith("|")
            ]
            if len(pipe_lines) >= 3:
                headers = [c.strip() for c in pipe_lines[0].strip("|").split("|")]
                for body_ln in pipe_lines[2:]:
                    cells = [c.strip() for c in body_ln.strip("|").split("|")]
                    if all(set(c) <= {":", "-", " "} for c in cells):
                        continue
                    rows.append(
                        {
                            headers[i]: (cells[i] if i < len(cells) else "")
                            for i in range(len(headers))
                        }
                    )

        for row in rows:
            norm_map = {_norm_col(k): v.strip() for k, v in row.items() if k}
            raw_id = next((norm_map[c] for c in norm_map if c in _REQ_ID_COLS), "").upper()
            if not raw_id:
                # Check if any cell matches REQ_ID_PATTERN directly.
                for val in row.values():
                    cand = val.strip().upper()
                    if _REQ_ID_RE.match(cand):
                        raw_id = cand
                        break
            if not raw_id or not _REQ_ID_RE.match(raw_id) or raw_id in seen_ids:
                continue

            summary = next((norm_map[c] for c in norm_map if c in _SUMMARY_COLS), "")
            if not summary:
                # Fallback to longest non-ID value in the row.
                candidates = [
                    v.strip()
                    for v in row.values()
                    if v.strip() and v.strip().upper() != raw_id
                ]
                summary = max(candidates, key=len) if candidates else f"Requirement {raw_id}"

            category = (
                next((norm_map[c] for c in norm_map if c in _CATEGORY_COLS), "")
                or (chunk.section or "").strip()
                or "Trade Finance"
            )
            mand_raw = next((norm_map[c] for c in norm_map if c in _MANDATORY_COLS), None)
            row_page = next((norm_map[c] for c in norm_map if c in _PAGE_COLS), "")
            page_ref = row_page or chunk.page_ref or "1"

            seen_ids.add(raw_id)
            extracted.append(
                RequirementItem(
                    req_id=raw_id,
                    category=category,
                    mandatory=_parse_mandatory(mand_raw, summary),
                    summary=summary,
                    page_ref=page_ref,
                )
            )

    return extracted


# --------------------------------------------------------------------------- 1. rfp_decomposer


def rfp_decomposer(
    state: BidOpsState,
    *,
    llm: LLMRouter | None = None,
    event_sink: EventSink | None = None,
) -> dict[str, Any]:
    state = _coerce_state(state)
    router = llm or get_llm()
    t0 = time.perf_counter()
    _emit(
        event_sink,
        StepEvent(
            thread_id=state.thread_id,
            node="rfp_decomposer",
            status="started",
            elapsed_ms=0,
            summary={"chunks": len(state.chunks)},
        ),
    )
    try:
        start_usage_tracking()
        deterministic = _extract_table_requirements(state.chunks)
        chunk_digest = "\n\n".join(
            f"[Chunk {c.chunk_id} | page={c.page_ref} | section={c.section or 'N/A'}]\n{c.text}"
            for c in state.chunks
        )
        prompt = scrub(
            "Extract all traceable banking RFP requirements with exact req_id, category, "
            "mandatory boolean, concise summary, and exact page_ref.\n\n"
            f"Pre-parsed table rows ({len(deterministic)}):\n"
            f"{json.dumps([r.model_dump() for r in deterministic], ensure_ascii=False)}\n\n"
            f"Masked RFP Chunks:\n{chunk_digest}"
        )
        llm_out = router.generate(
            "fast",
            prompt,
            RequirementList,
            task="decompose",
            context={
                "deterministic": [r.model_dump() for r in deterministic],
                "chunks": [c.model_dump() for c in state.chunks],
            },
        )

        # Deterministic table rows take precedence for exact page_ref & mandatory fidelity;
        # LLM additions are appended if they carry valid non-duplicate req_ids.
        by_id: dict[str, RequirementItem] = {r.req_id: r for r in deterministic}
        for item in llm_out.requirements:
            if item.req_id not in by_id:
                by_id[item.req_id] = item
        requirements = list(by_id.values())

        summary = {
            "requirements": len(requirements),
            "mandatory": sum(1 for r in requirements if r.mandatory),
        }
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="rfp_decomposer",
                status="completed",
                elapsed_ms=_elapsed_ms(t0),
                summary=summary,
            ),
        )
        token_usage = _merge_token_usage(state.token_usage, snapshot_usage())
        return {"requirements": requirements, "token_usage": token_usage}
    except GraphInterrupt:
        raise
    except Exception as exc:
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="rfp_decomposer",
                status="error",
                elapsed_ms=_elapsed_ms(t0),
                summary={"error": str(exc)},
            ),
        )
        raise


# --------------------------------------------------------------------------- 1b. bid_qualifier (Node 0 Go/No-Go)


def _align_qualification_citations(
    qual: BidQualificationOutput,
    req_map: dict[str, RequirementItem],
) -> BidQualificationOutput:
    """Canonicalize Go/No-Go evidence_refs and ClarificationQuestion citations to parsed requirements."""
    if not req_map:
        return qual

    fallback_req = next(iter(req_map.values()))
    aligned_dims: list[GoNoGoDimension] = []
    for dim in qual.go_no_go.dimensions:
        valid_refs: list[str] = []
        for r_id in dim.evidence_refs:
            if r_id in req_map and r_id not in valid_refs:
                valid_refs.append(r_id)
        if not valid_refs:
            valid_refs = [fallback_req.req_id]
        aligned_dims.append(dim.model_copy(update={"evidence_refs": valid_refs}))

    aligned_gng = qual.go_no_go.model_copy(update={"dimensions": aligned_dims})

    aligned_qs: list[ClarificationQuestion] = []
    for idx, q in enumerate(qual.clarification_questions, start=1):
        target_req = req_map.get(q.req_id, fallback_req)
        aligned_qs.append(
            q.model_copy(
                update={
                    "q_id": q.q_id or f"CQ-{idx:02d}",
                    "req_id": target_req.req_id,
                    "page_ref": target_req.page_ref,
                    "category": q.category or target_req.category,
                }
            )
        )

    return BidQualificationOutput(
        go_no_go=aligned_gng,
        clarification_questions=aligned_qs,
    )


def bid_qualifier(
    state: BidOpsState,
    *,
    llm: LLMRouter | None = None,
    event_sink: EventSink | None = None,
) -> dict[str, Any]:
    state = _coerce_state(state)
    router = llm or get_llm()
    t0 = time.perf_counter()
    _emit(
        event_sink,
        StepEvent(
            thread_id=state.thread_id,
            node="bid_qualifier",
            status="started",
            elapsed_ms=0,
            summary={"requirements": len(state.requirements)},
        ),
    )

    try:
        start_usage_tracking()
        req_payload = [r.model_dump() for r in state.requirements]
        prompt = scrub(
            "Perform an executive BFSI Go/No-Go bid qualification across 5 weighted dimensions "
            "(Domain Fit 0.25, Regulatory Feasibility 0.25, COTS Coverage 0.20, Timeline Realism 0.15, "
            "Delivery Risk 0.15) and generate 6-8 pre-bid vendor clarification questions for ambiguous "
            "volumes, SLAs, regulatory gateways, and legacy interfaces. Every evidence_ref and question "
            "must cite an exact req_id and page_ref from the parsed requirements.\n\n"
            f"Parsed Requirements:\n{json.dumps(req_payload, ensure_ascii=False)}"
        )
        raw_qual = router.generate(
            "fast",
            prompt,
            BidQualificationOutput,
            task="qualify",
            context={"requirements": req_payload},
        )
        aligned = _align_qualification_citations(raw_qual, state.requirement_index())
        gng = aligned.go_no_go
        questions = aligned.clarification_questions
        token_usage = _merge_token_usage(state.token_usage, snapshot_usage())

        blocker_qs = sum(1 for q in questions if q.priority == "Blocker")
        summary = {
            "decision": gng.decision,
            "score": gng.composite_score,
            "clarifications": len(questions),
            "blockers": blocker_qs,
        }
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="bid_qualifier",
                status="completed",
                elapsed_ms=_elapsed_ms(t0),
                summary=summary,
            ),
        )

        updates: dict[str, Any] = {
            "go_no_go": gng,
            "clarification_questions": questions,
            "token_usage": token_usage,
        }

        if state.stop_on_no_bid and gng.decision == "NO_BID":
            halted_state = state.model_copy(update=updates)
            updates["traceability_flags"] = traceability.validate(halted_state)
            _emit(
                event_sink,
                StepEvent(
                    thread_id=state.thread_id,
                    node="bid_qualifier",
                    status="halted_no_bid",
                    elapsed_ms=_elapsed_ms(t0),
                    summary=summary,
                ),
            )

        return updates
    except GraphInterrupt:
        raise
    except Exception as exc:
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="bid_qualifier",
                status="error",
                elapsed_ms=_elapsed_ms(t0),
                summary={"error": str(exc)},
            ),
        )
        raise


# --------------------------------------------------------------------------- 2. fit_gap_agent


def fit_gap_agent(
    state: BidOpsState,
    *,
    kb_client: KBClient | None = None,
    llm: LLMRouter | None = None,
    event_sink: EventSink | None = None,
) -> dict[str, Any]:
    state = _coerce_state(state)
    kb = kb_client or get_kb_client()
    router = llm or get_llm()
    min_score = float(os.getenv("FIT_GAP_MIN_SCORE", "0.0"))

    t0 = time.perf_counter()
    _emit(
        event_sink,
        StepEvent(
            thread_id=state.thread_id,
            node="fit_gap_agent",
            status="started",
            elapsed_ms=0,
            summary={"requirements": len(state.requirements)},
        ),
    )
    try:
        start_usage_tracking()
        fit_gap: list[FitGapItem] = []
        kb_evidence: dict[str, KBChunk] = dict(state.kb_evidence)

        for req in state.requirements:
            query = f"{req.category}: {req.summary}"
            raw_hits = kb.search(query=query, domain_filter=None, top_k=5)
            # Exclude sample_rfp domain defensively so RFP text is never cited as vendor capability.
            hits = [h for h in raw_hits if h.domain != "sample_rfp"]
            best_score = max((h.score for h in hits), default=-1.0)

            if not hits or best_score < min_score:
                fit_gap.append(
                    FitGapItem(
                        citation=req.citation,
                        score=FitScore.NEEDS_SME,
                        confidence=0.0,
                        vendor_notes={
                            v: "Needs SME verification — no grounded KB chunk met retrieval threshold."
                            for v in VENDORS
                        },
                        reference_chunk_ids=[],
                        rationale=(
                            "No grounded banking-rag knowledge-base chunk matched above "
                            "FIT_GAP_MIN_SCORE; marked Needs SME per Guardrail #2."
                        ),
                    )
                )
                continue

            hit_map = {h.chunk_id: h for h in hits}
            kb_evidence.update(hit_map)

            # Guardrail #2: prompt contains ONLY the masked requirement and retrieved KB chunks.
            chunks_block = "\n\n".join(
                f"[chunk_id={h.chunk_id} | source={h.source} | domain={h.domain} | section={h.section}]\n{h.text}"
                for h in hits
            )
            prompt = scrub(
                "Assess vendor Fit-Gap strictly using ONLY the retrieved banking-rag chunks below. "
                "If chunks do not support a claim, return score='Needs SME' with empty reference_chunk_ids.\n\n"
                f"Requirement ({req.req_id}, page {req.page_ref}, category={req.category}, mandatory={req.mandatory}):\n"
                f"{req.summary}\n\n"
                f"Retrieved Knowledge-Base Chunks:\n{chunks_block}"
            )
            assessment = router.generate(
                "reasoning",
                prompt,
                FitGapAssessment,
                task="fit_gap",
                context={
                    "requirement": req.model_dump(),
                    "chunks": [h.model_dump() for h in hits],
                },
            )

            # Enforce reference_chunk_ids ⊆ retrieved hit IDs.
            valid_refs = [cid for cid in assessment.reference_chunk_ids if cid in hit_map]
            final_score = assessment.score
            final_conf = assessment.confidence
            final_rationale = assessment.rationale.strip() or "Assessed against retrieved KB chunks."

            if final_score is not FitScore.NEEDS_SME and not valid_refs:
                final_score = FitScore.NEEDS_SME
                final_conf = min(final_conf, 0.3)
                final_rationale = (
                    f"Downgraded to Needs SME because no retrieved KB chunk was cited. {final_rationale}"
                )

            fit_gap.append(
                FitGapItem(
                    citation=req.citation,
                    score=final_score,
                    confidence=final_conf,
                    vendor_notes=assessment.vendor_notes,
                    reference_chunk_ids=valid_refs,
                    rationale=final_rationale,
                )
            )

        counts = Counter(item.score.value for item in fit_gap)
        summary: dict[str, Any] = {
            FitScore.OUT_OF_BOX.value: counts.get(FitScore.OUT_OF_BOX.value, 0),
            FitScore.CONFIG.value: counts.get(FitScore.CONFIG.value, 0),
            FitScore.CUSTOM_BUILD.value: counts.get(FitScore.CUSTOM_BUILD.value, 0),
            FitScore.NEEDS_SME.value: counts.get(FitScore.NEEDS_SME.value, 0),
            "kb_chunks": len(kb_evidence),
        }
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="fit_gap_agent",
                status="completed",
                elapsed_ms=_elapsed_ms(t0),
                summary=summary,
            ),
        )
        token_usage = _merge_token_usage(state.token_usage, snapshot_usage())
        return {"fit_gap": fit_gap, "kb_evidence": kb_evidence, "token_usage": token_usage}
    except GraphInterrupt:
        raise
    except Exception as exc:
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="fit_gap_agent",
                status="error",
                elapsed_ms=_elapsed_ms(t0),
                summary={"error": str(exc)},
            ),
        )
        raise


# --------------------------------------------------------------------------- 3. safe_architect


def _align_plan_citations(plan: SafePlan, req_map: dict[str, RequirementItem]) -> SafePlan:
    """Repair any page_ref drift on real-LLM citations against canonical parsed requirements."""
    if not req_map:
        return plan

    fallback_cit = next(iter(req_map.values())).citation

    def _clean_cits(cits: list[Citation]) -> list[Citation]:
        fixed: list[Citation] = []
        for c in cits:
            if c.req_id in req_map:
                canonical = req_map[c.req_id].citation
                if canonical not in fixed:
                    fixed.append(canonical)
        return fixed or [fallback_cit]

    new_epics: list[Epic] = []
    for ep in plan.epics:
        new_stories = [
            st.model_copy(update={"citations": _clean_cits(st.citations)})
            for st in ep.stories
        ]
        new_epics.append(
            ep.model_copy(
                update={
                    "citations": _clean_cits(ep.citations),
                    "stories": new_stories,
                }
            )
        )
    total_sp = sum(e.story_points for e in new_epics) or plan.total_story_points
    return plan.model_copy(update={"epics": new_epics, "total_story_points": total_sp})


def safe_architect(
    state: BidOpsState,
    *,
    llm: LLMRouter | None = None,
    event_sink: EventSink | None = None,
) -> dict[str, Any]:
    state = _coerce_state(state)
    router = llm or get_llm()

    # If state.risks already contains findings from a prior Red-Team pass, this execution is a revision pass.
    is_revision = len(state.risks) > 0
    effective_revision = state.revision_count + 1 if is_revision else state.revision_count

    t0 = time.perf_counter()
    _emit(
        event_sink,
        StepEvent(
            thread_id=state.thread_id,
            node="safe_architect",
            status="started",
            elapsed_ms=0,
            summary={"revision": effective_revision},
        ),
    )
    try:
        crit_notes = "\n".join(
            f"- [{r.severity.value}] {r.risk_id} ({r.category}): {r.description} -> Mitigation: {r.mitigation}"
            for r in state.risks
        )
        req_lines = "\n".join(
            f"- {r.req_id} (p.{r.page_ref}, {r.category}, mandatory={r.mandatory}): {r.summary}"
            for r in state.requirements
        )
        fg_lines = "\n".join(
            f"- {f.citation.req_id} (p.{f.citation.page_ref}): {f.score.value} — {f.rationale}"
            for f in state.fit_gap
        )

        prompt = scrub(
            "Design a SAFe Program Increment (PI) delivery plan and Mermaid `flowchart LR` architecture "
            "diagram (quote all node labels) citing valid RFP req_id and page_ref anchors. "
            "Account for UAT waves, data migration, cutover dress rehearsals, and compliance sign-off buffers.\n\n"
            f"Revision pass: {effective_revision}\n"
            + (f"Prior Red-Team findings to remediate:\n{crit_notes}\n\n" if crit_notes else "")
            + f"Requirements:\n{req_lines}\n\nFit-Gap Assessments:\n{fg_lines}"
        )

        start_usage_tracking()
        raw_plan = router.generate(
            "reasoning",
            prompt,
            SafePlan,
            task="safe",
            context={
                "requirements": [r.model_dump() for r in state.requirements],
                "fit_gap": [f.model_dump() for f in state.fit_gap],
                "risks": [r.model_dump() for r in state.risks],
                "revision": effective_revision,
            },
        )
        plan = _align_plan_citations(raw_plan, state.requirement_index())

        summary = {
            "epics": len(plan.epics),
            "story_points": plan.total_story_points,
            "estimated_sprints": plan.estimated_sprints,
            "revision": effective_revision,
        }
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="safe_architect",
                status="completed",
                elapsed_ms=_elapsed_ms(t0),
                summary=summary,
            ),
        )
        token_usage = _merge_token_usage(state.token_usage, snapshot_usage())
        return {"safe_plan": plan, "revision_count": effective_revision, "token_usage": token_usage}
    except GraphInterrupt:
        raise
    except Exception as exc:
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="safe_architect",
                status="error",
                elapsed_ms=_elapsed_ms(t0),
                summary={"error": str(exc)},
            ),
        )
        raise


# --------------------------------------------------------------------------- 4. red_team_reviewer


def _run_bfsi_rule_prechecks(state: BidOpsState) -> list[str]:
    """Deterministic BFSI compliance & realism audit checks feeding the Red-Team prompt."""
    notes: list[str] = []
    req_map = state.requirement_index()

    for fg in state.fit_gap:
        req = req_map.get(fg.citation.req_id)
        if req is None:
            continue
        hay = f"{req.category} {req.summary}".lower()
        if fg.score is FitScore.OUT_OF_BOX and any(
            k in hay for k in ("edpms", "idpms", "xos", "fiu-ind", "legacy", "migration")
        ):
            notes.append(
                f"Build-vs-Buy warning: {req.req_id} (p.{req.page_ref}) involves India statutory reporting "
                "or legacy migration yet was scored Out-of-Box."
            )

    if state.safe_plan is not None:
        plan_blob = (
            state.safe_plan.mermaid
            + " "
            + " ".join(f"{e.title} {' '.join(s.title for s in e.stories)}" for e in state.safe_plan.epics)
        ).lower()
        if not any(k in plan_blob for k in ("sovereign", "ap-south", "localisation", "localization")):
            notes.append(
                "Regulatory gap: SAFe architecture lacks explicit RBI 2018 payment data localisation / "
                "India sovereign cloud boundary."
            )
        if not any(k in plan_blob for k in ("uat", "rehearsal", "cutover", "migration")):
            notes.append(
                "Delivery sanity gap: SAFe backlog lacks explicit UAT wave, data migration, or cutover rehearsal stories."
            )

    return notes


def red_team_reviewer(
    state: BidOpsState,
    *,
    llm: LLMRouter | None = None,
    event_sink: EventSink | None = None,
) -> dict[str, Any]:
    state = _coerce_state(state)
    router = llm or get_llm()

    t0 = time.perf_counter()
    _emit(
        event_sink,
        StepEvent(
            thread_id=state.thread_id,
            node="red_team_reviewer",
            status="started",
            elapsed_ms=0,
            summary={"revision_count": state.revision_count},
        ),
    )
    try:
        start_usage_tracking()
        pre_checks = _run_bfsi_rule_prechecks(state)
        prompt = scrub(
            "Perform an adversarial BFSI Red-Team review across regulatory compliance (RBI data localisation, "
            "KYC/AML, encryption, audit), ISO 20022/SWIFT standards coexistence, Build-vs-Buy realism "
            "(EDPMS/IDPMS & legacy core integration), and SAFe delivery buffers. Every risk must cite valid "
            "req_id and page_ref.\n\n"
            f"Current revision_count: {state.revision_count}\n"
            f"Rule pre-check findings:\n{json.dumps(pre_checks, ensure_ascii=False)}\n\n"
            f"Requirements:\n{json.dumps([r.model_dump() for r in state.requirements], ensure_ascii=False)}\n\n"
            f"Fit-Gap:\n{json.dumps([f.model_dump() for f in state.fit_gap], ensure_ascii=False)}\n\n"
            f"SAFe Plan:\n{state.safe_plan.model_dump_json() if state.safe_plan else 'null'}"
        )

        report = router.generate(
            "reasoning",
            prompt,
            RedTeamReport,
            task="red_team",
            context={
                "requirements": [r.model_dump() for r in state.requirements],
                "fit_gap": [f.model_dump() for f in state.fit_gap],
                "safe_plan": state.safe_plan.model_dump() if state.safe_plan else None,
                "revision_count": state.revision_count,
                "pre_checks": pre_checks,
            },
        )

        updated_state = state.model_copy(update={"risks": report.risks})
        flags = traceability.validate(updated_state)

        sev_counts = Counter(r.severity.value for r in report.risks)
        summary = {
            "critical": sev_counts.get(Severity.CRITICAL.value, 0),
            "high": sev_counts.get(Severity.HIGH.value, 0),
            "medium": sev_counts.get(Severity.MEDIUM.value, 0),
            "low": sev_counts.get(Severity.LOW.value, 0),
            "traceability_flags": len(flags),
            "revision_count": state.revision_count,
        }
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="red_team_reviewer",
                status="completed",
                elapsed_ms=_elapsed_ms(t0),
                summary=summary,
            ),
        )
        token_usage = _merge_token_usage(state.token_usage, snapshot_usage())
        return {"risks": report.risks, "traceability_flags": flags, "token_usage": token_usage}
    except GraphInterrupt:
        raise
    except Exception as exc:
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="red_team_reviewer",
                status="error",
                elapsed_ms=_elapsed_ms(t0),
                summary={"error": str(exc)},
            ),
        )
        raise


# --------------------------------------------------------------------------- 5. human_review (HITL Gate)


def human_review(
    state: BidOpsState,
    *,
    event_sink: EventSink | None = None,
) -> dict[str, Any]:
    state = _coerce_state(state)
    t0 = time.perf_counter()

    # LangGraph re-executes `human_review` from the top on `Command(resume=...)`.
    # Emitting `interrupted` inside `except GraphInterrupt:` guarantees it fires ONLY when pausing,
    # never duplicating on resume.
    try:
        payload_raw = interrupt(
            {
                "thread_id": state.thread_id,
                "fit_gap_count": len(state.fit_gap),
                "traceability_flags": state.traceability_flags,
            }
        )
    except GraphInterrupt:
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="human_review",
                status="interrupted",
                elapsed_ms=_elapsed_ms(t0),
                summary={
                    "fit_gap": len(state.fit_gap),
                    "traceability_flags": len(state.traceability_flags),
                },
            ),
        )
        raise

    payload = (
        payload_raw
        if isinstance(payload_raw, ApprovalPayload)
        else ApprovalPayload.model_validate(payload_raw or {})
    )

    req_map = state.requirement_index()
    edits_by_id = {edit.req_id: edit for edit in payload.fit_gap}
    for req_id in edits_by_id:
        if req_id not in req_map:
            raise ValueError(f"Unknown req_id '{req_id}' in human approval payload")

    updated_fit_gap: list[FitGapItem] = []
    applied_count = 0
    for item in state.fit_gap:
        edit = edits_by_id.get(item.citation.req_id)
        if edit is None:
            updated_fit_gap.append(item)
            continue

        new_score = edit.score if edit.score is not None else item.score
        new_notes = (
            edit.architect_notes if edit.architect_notes is not None else item.architect_notes
        )
        new_refs = list(item.reference_chunk_ids)
        if new_score is not FitScore.NEEDS_SME and not new_refs:
            new_refs = [f"HUMAN-ATTESTED:{payload.approver}"]

        updated_fit_gap.append(
            FitGapItem(
                citation=item.citation,
                score=new_score,
                confidence=item.confidence,
                vendor_notes=item.vendor_notes,
                reference_chunk_ids=new_refs,
                rationale=item.rationale,
                architect_notes=new_notes,
                human_edited=True,
            )
        )
        applied_count += 1

    next_state = state.model_copy(
        update={
            "fit_gap": updated_fit_gap,
            "human_approved": True,
            "approver": payload.approver,
        }
    )
    flags = traceability.validate(next_state)

    _emit(
        event_sink,
        StepEvent(
            thread_id=state.thread_id,
            node="human_review",
            status="completed",
            elapsed_ms=_elapsed_ms(t0),
            summary={"approver": payload.approver, "edits_applied": applied_count},
        ),
    )
    return {
        "fit_gap": updated_fit_gap,
        "human_approved": True,
        "approver": payload.approver,
        "traceability_flags": flags,
    }


# --------------------------------------------------------------------------- 6. export


def export(
    state: BidOpsState,
    *,
    event_sink: EventSink | None = None,
) -> dict[str, Any]:
    state = _coerce_state(state)
    t0 = time.perf_counter()
    _emit(
        event_sink,
        StepEvent(
            thread_id=state.thread_id,
            node="export",
            status="started",
            elapsed_ms=0,
            summary={},
        ),
    )
    try:
        out_root = Path(os.getenv("OUTPUT_DIR", "./output")) / state.thread_id
        out_root.mkdir(parents=True, exist_ok=True)

        xlsx_path = write_rtm(state, out_root / "rtm.xlsx")
        docx_path = write_brief(state, out_root / "proposal_brief.docx")
        clar_path = write_clarifications(state, out_root / "prebid_clarifications.xlsx")
        exports = {
            "xlsx": str(xlsx_path),
            "docx": str(docx_path),
            "clarifications": str(clar_path),
        }

        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="export",
                status="export_ready",
                elapsed_ms=_elapsed_ms(t0),
                summary={"exports": exports},
            ),
        )
        return {"exports": exports}
    except GraphInterrupt:
        raise
    except Exception as exc:
        _emit(
            event_sink,
            StepEvent(
                thread_id=state.thread_id,
                node="export",
                status="error",
                elapsed_ms=_elapsed_ms(t0),
                summary={"error": str(exc)},
            ),
        )
        raise
