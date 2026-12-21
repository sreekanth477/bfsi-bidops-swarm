"""Strict requirement & KB-evidence traceability validator (Guardrails #1 & #2)."""

from __future__ import annotations

from backend.graph.state import BidOpsState, Citation, FitScore


def validate(state: BidOpsState) -> list[str]:
    """Return human-readable traceability violation flags for `state` (empty list == clean)."""
    flags: list[str] = []
    req_map = state.requirement_index()

    def _verify_citation(owner: str, cit: Citation) -> None:
        req = req_map.get(cit.req_id)
        if req is None:
            flags.append(
                f"{owner}: cites unknown req_id '{cit.req_id}' (not in parsed requirements)"
            )
        elif req.page_ref != cit.page_ref:
            flags.append(
                f"{owner}: page_ref mismatch for {cit.req_id} "
                f"(cited '{cit.page_ref}', expected '{req.page_ref}')"
            )

    covered_reqs: set[str] = set()
    for item in state.fit_gap:
        rid = item.citation.req_id
        owner = f"FitGap[{rid}]"
        _verify_citation(owner, item.citation)
        covered_reqs.add(rid)

        if item.score is not FitScore.NEEDS_SME and not item.reference_chunk_ids:
            flags.append(
                f"{owner}: score '{item.score.value}' has no supporting KB reference_chunk_ids"
            )

        for chunk_id in item.reference_chunk_ids:
            if item.human_edited and chunk_id.startswith("HUMAN-ATTESTED:"):
                continue
            if chunk_id not in state.kb_evidence:
                flags.append(
                    f"{owner}: reference_chunk_id '{chunk_id}' not found in state.kb_evidence"
                )

    halted_early_no_bid = bool(
        state.stop_on_no_bid
        and state.go_no_go is not None
        and state.go_no_go.decision == "NO_BID"
        and not state.fit_gap
    )

    if state.go_no_go is not None:
        for dim in state.go_no_go.dimensions:
            d_owner = f"GoNoGo[{dim.name}]"
            for ref_id in dim.evidence_refs:
                if ref_id not in req_map:
                    flags.append(
                        f"{d_owner}: cites unknown req_id '{ref_id}' (not in parsed requirements)"
                    )

    for cq in state.clarification_questions:
        cq_owner = f"Clarification[{cq.q_id}]"
        _verify_citation(cq_owner, cq.citation)

    if not halted_early_no_bid:
        for req in state.requirements:
            if req.req_id not in covered_reqs:
                flags.append(f"Requirement[{req.req_id}]: missing Fit-Gap assessment entry")

    if state.safe_plan is not None:
        for epic in state.safe_plan.epics:
            ep_owner = f"Epic[{epic.epic_id}]"
            if not epic.citations:
                flags.append(f"{ep_owner}: missing requirement citations")
            for cit in epic.citations:
                _verify_citation(ep_owner, cit)

            for story in epic.stories:
                st_owner = f"Story[{story.story_id}]"
                if not story.citations:
                    flags.append(f"{st_owner}: missing requirement citations")
                for cit in story.citations:
                    _verify_citation(st_owner, cit)

    for risk in state.risks:
        rk_owner = f"Risk[{risk.risk_id}]"
        if not risk.citations:
            flags.append(f"{rk_owner}: missing requirement citations")
        for cit in risk.citations:
            _verify_citation(rk_owner, cit)

    return flags
