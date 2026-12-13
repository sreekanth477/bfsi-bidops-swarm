"""Word (.docx) Executive Proposal Brief exporter with zero-placeholder enforcement."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import re

from docx import Document
from docx.shared import Inches, Pt, RGBColor

from backend.graph.state import BidOpsState, Citation, FitGapItem, FitScore

BRIEF_SECTIONS: list[str] = [
    "Executive Summary",
    "Fit-Gap Summary",
    "Build-vs-Buy Analysis",
    "SAFe Delivery Plan",
    "Red-Team Risk Register",
    "Assumptions",
]

# Checklist #5: reject any placeholder token anywhere in the assembled brief.
_PLACEHOLDER_RE = re.compile(r"\{\{|\}\}|\bTODO\b|\bTBD\b", re.IGNORECASE)


def _format_citations(citations: list[Citation]) -> str:
    return ", ".join(f"{c.req_id} (p.{c.page_ref})" for c in citations)


def _assert_no_placeholders(doc: Document) -> None:
    for para in doc.paragraphs:
        match = _PLACEHOLDER_RE.search(para.text)
        if match:
            raise ValueError(
                f"Export integrity violation: placeholder token '{match.group(0)}' found in paragraph: "
                f"{para.text[:120]!r}"
            )
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                match = _PLACEHOLDER_RE.search(cell.text)
                if match:
                    raise ValueError(
                        f"Export integrity violation: placeholder token '{match.group(0)}' found in table cell: "
                        f"{cell.text[:120]!r}"
                    )


def _add_styled_table(doc: Document, headers: list[str], rows: list[list[str]]) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    hdr_cells = table.rows[0].cells
    for idx, title in enumerate(headers):
        hdr_cells[idx].text = title
        for run in hdr_cells[idx].paragraphs[0].runs:
            run.bold = True
            run.font.size = Pt(9.5)

    for row_vals in rows:
        cells = table.add_row().cells
        for idx, val in enumerate(row_vals):
            cells[idx].text = val
            for para in cells[idx].paragraphs:
                for run in para.runs:
                    run.font.size = Pt(9)


def write_brief(state: BidOpsState, out: Path) -> Path:
    """Write formatted `.docx` Executive Proposal Brief; raises `ValueError` on placeholder tokens."""
    out_path = Path(out)
    if out_path.suffix.lower() != ".docx":
        out_path = out_path / "proposal_brief.docx"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    doc = Document()
    for section in doc.sections:
        section.left_margin = Inches(0.75)
        section.right_margin = Inches(0.75)
        section.top_margin = Inches(0.75)
        section.bottom_margin = Inches(0.75)

    title_para = doc.add_heading(f"Executive Proposal Brief — {state.rfp_name}", level=0)
    for run in title_para.runs:
        run.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    meta = doc.add_paragraph(
        f"Thread ID: {state.thread_id}  |  Human Approved: {'Yes' if state.human_approved else 'Pending'}  |  "
        f"Approver: {state.approver or 'Pending Review'}  |  Revisions: {state.revision_count}"
    )
    for run in meta.runs:
        run.font.size = Pt(9.5)
        run.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    total_reqs = len(state.requirements)
    mandatory_reqs = sum(1 for r in state.requirements if r.mandatory)
    counts = Counter(fg.score.value for fg in state.fit_gap)
    fg_by_req: dict[str, FitGapItem] = {fg.citation.req_id: fg for fg in state.fit_gap}

    # ------------------------------------------------------------------ 1. Executive Summary
    doc.add_heading(BRIEF_SECTIONS[0], level=1)
    sp_total = state.safe_plan.total_story_points if state.safe_plan else 0
    sprints_total = state.safe_plan.estimated_sprints if state.safe_plan else 0
    epic_count = len(state.safe_plan.epics) if state.safe_plan else 0
    doc.add_paragraph(
        f"This Executive Proposal Brief presents the grounded solution response for {state.rfp_name}. "
        f"Across {total_reqs} extracted RFP requirements ({mandatory_reqs} mandatory), every Fit-Gap "
        f"classification, SAFe Program Increment (PI) epic, story-point estimate, and Red-Team compliance "
        f"risk is strictly anchored to parsed RFP requirement IDs and page references, backed by retrieved "
        f"banking-rag knowledge-base chunks."
    )
    doc.add_paragraph(
        f"Delivery is structured across {epic_count} SAFe epics totalling {sp_total} story points "
        f"({sprints_total} estimated two-week sprints, inclusive of IP, multi-wave UAT, cutover rehearsals, "
        f"and regulatory compliance sign-off buffers). Traceability audit status: "
        f"{'Clean (0 flags)' if not state.traceability_flags else f'{len(state.traceability_flags)} flag(s) noted'}."
    )

    # ------------------------------------------------------------------ 2. Fit-Gap Summary
    doc.add_heading(BRIEF_SECTIONS[1], level=1)
    denom = max(1, len(state.fit_gap) or total_reqs)
    summary_rows: list[list[str]] = []
    for score_enum in (
        FitScore.OUT_OF_BOX,
        FitScore.CONFIG,
        FitScore.CUSTOM_BUILD,
        FitScore.NEEDS_SME,
    ):
        cnt = counts.get(score_enum.value, 0)
        pct = f"{(100.0 * cnt / denom):.1f}%"
        label = (
            f"{score_enum.value} (Needs SME Verification)"
            if score_enum is FitScore.NEEDS_SME
            else score_enum.value
        )
        summary_rows.append([label, str(cnt), pct])
    _add_styled_table(doc, ["Fit-Gap Classification", "Requirement Count", "Share"], summary_rows)

    # ------------------------------------------------------------------ 3. Build-vs-Buy Analysis
    doc.add_heading(BRIEF_SECTIONS[2], level=1)
    bvb_rows: list[list[str]] = []
    for req in state.requirements:
        fg = fg_by_req.get(req.req_id)
        citation_label = f"{req.req_id} (p.{req.page_ref})"
        if fg is not None:
            vendor_summary = "; ".join(f"{k}: {v}" for k, v in fg.vendor_notes.items())
            rationale_col = f"{fg.rationale}" + (f" [{vendor_summary}]" if vendor_summary else "")
            evidence_col = ", ".join(fg.reference_chunk_ids) or "None (Needs SME)"
            notes_col = fg.architect_notes or "Reviewed"
            score_col = fg.score.value
        else:
            score_col = FitScore.NEEDS_SME.value
            rationale_col = "Unassessed — requires SME verification."
            evidence_col = "None"
            notes_col = "Pending"

        bvb_rows.append(
            [
                citation_label,
                req.category,
                score_col,
                rationale_col,
                evidence_col,
                notes_col,
            ]
        )
    if bvb_rows:
        _add_styled_table(
            doc,
            ["Citation", "Category", "Score", "Rationale & Indicative Vendor Fit", "KB Evidence", "Architect Notes"],
            bvb_rows,
        )
    else:
        doc.add_paragraph("No requirements available for Build-vs-Buy comparison.")

    # ------------------------------------------------------------------ 4. SAFe Delivery Plan
    doc.add_heading(BRIEF_SECTIONS[3], level=1)
    if state.safe_plan is not None:
        doc.add_paragraph(
            f"Total Story Points: {state.safe_plan.total_story_points}  |  "
            f"Estimated Sprints: {state.safe_plan.estimated_sprints}  |  "
            f"Architecture Revisions Applied: {state.revision_count}"
        )
        arch_label = doc.add_paragraph("Target Reference Architecture (Mermaid):")
        arch_label.runs[0].bold = True
        code_para = doc.add_paragraph()
        code_run = code_para.add_run(state.safe_plan.mermaid)
        code_run.font.name = "Consolas"
        code_run.font.size = Pt(8.5)

        epic_rows: list[list[str]] = []
        for ep in state.safe_plan.epics:
            story_lines = "; ".join(
                f"{s.story_id}: {s.title} ({s.story_points} SP)" for s in ep.stories
            )
            epic_rows.append(
                [
                    f"PI {ep.pi}",
                    ep.epic_id,
                    ep.title,
                    str(ep.story_points),
                    _format_citations(ep.citations),
                    story_lines or "Epic-level allocation",
                ]
            )
        _add_styled_table(
            doc,
            ["PI", "Epic ID", "Epic Title", "Story Points", "Citations", "User Stories"],
            epic_rows,
        )
    else:
        doc.add_paragraph("No SAFe delivery plan generated.")

    # ------------------------------------------------------------------ 5. Red-Team Risk Register
    doc.add_heading(BRIEF_SECTIONS[4], level=1)
    if state.risks:
        risk_rows = [
            [
                r.risk_id,
                r.severity.value,
                r.category,
                _format_citations(r.citations),
                r.description,
                r.mitigation,
            ]
            for r in state.risks
        ]
        _add_styled_table(
            doc,
            ["Risk ID", "Severity", "Category", "Citations", "Description", "Mitigation"],
            risk_rows,
        )
    else:
        doc.add_paragraph("No residual Red-Team risks recorded.")

    # ------------------------------------------------------------------ 6. Assumptions
    doc.add_heading(BRIEF_SECTIONS[5], level=1)
    assumptions = (
        state.safe_plan.assumptions
        if (state.safe_plan and state.safe_plan.assumptions)
        else [
            "All vendor capability evaluations are indicative based on retrieved banking-rag reference chunks and subject to formal vendor confirmation.",
            "Delivery assumes dedicated client SME availability across UAT waves and cutover dress rehearsals.",
        ]
    )
    for item in assumptions:
        doc.add_paragraph(item, style="List Bullet")

    # Checklist #5 enforcement before persisting to disk.
    _assert_no_placeholders(doc)

    doc.save(out_path)
    return out_path
