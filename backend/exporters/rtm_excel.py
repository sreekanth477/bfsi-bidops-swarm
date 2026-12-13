"""Excel (.xlsx) Requirement Traceability Matrix (RTM) exporter."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from backend.graph.state import BidOpsState, FitGapItem, FitScore, Severity

RTM_HEADERS: list[str] = [
    "Req ID",
    "Page Ref",
    "Category",
    "Mandatory",
    "Requirement",
    "Score",
    "Confidence",
    "Vendor Notes",
    "KB Evidence (chunk IDs)",
    "Architect Notes",
    "Traceability Flag",
]

_HEADER_FILL = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_BODY_FONT = Font(name="Calibri", size=10, color="111827")
_BOLD_FONT = Font(name="Calibri", size=10, bold=True, color="111827")

_THIN_SIDE = Side(style="thin", color="CBD5E1")
_CELL_BORDER = Border(left=_THIN_SIDE, right=_THIN_SIDE, top=_THIN_SIDE, bottom=_THIN_SIDE)

_SCORE_STYLES: dict[str, tuple[PatternFill, Font]] = {
    FitScore.OUT_OF_BOX.value: (
        PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="166534"),
    ),
    FitScore.CONFIG.value: (
        PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="1E40AF"),
    ),
    FitScore.CUSTOM_BUILD.value: (
        PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="92400E"),
    ),
    FitScore.NEEDS_SME.value: (
        PatternFill(start_color="FFE4E6", end_color="FFE4E6", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="9F1239"),
    ),
}

_SEVERITY_STYLES: dict[str, tuple[PatternFill, Font]] = {
    Severity.CRITICAL.value: (
        PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="991B1B"),
    ),
    Severity.HIGH.value: (
        PatternFill(start_color="FFEDD5", end_color="FFEDD5", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="9A3412"),
    ),
    Severity.MEDIUM.value: (
        PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="854D0E"),
    ),
    Severity.LOW.value: (
        PatternFill(start_color="E0F2FE", end_color="E0F2FE", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="075985"),
    ),
}


def _format_vendor_notes(fg: FitGapItem | None) -> str:
    if fg is None:
        return ""
    if fg.vendor_notes:
        return "\n".join(f"{vendor}: {note}" for vendor, note in fg.vendor_notes.items())
    return fg.rationale


def _flags_for_req(req_id: str, flags: list[str]) -> str:
    matched = [f for f in flags if req_id in f]
    return "; ".join(matched) if matched else ""


def _style_header_row(ws, headers: list[str], widths: list[int]) -> None:
    ws.append(headers)
    for col_idx, width in enumerate(widths, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        cell.border = _CELL_BORDER
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    ws.row_dimensions[1].height = 26
    ws.freeze_panes = "A2"


def write_rtm(state: BidOpsState, out: Path) -> Path:
    """Write formatted `.xlsx` Requirement Traceability Matrix with `RTM`, `Risks`, and `Legend` sheets."""
    out_path = Path(out)
    if out_path.suffix.lower() != ".xlsx":
        out_path = out_path / "rtm.xlsx"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()

    # ------------------------------------------------------------------ 1. RTM
    ws_rtm = wb.active
    ws_rtm.title = "RTM"
    rtm_widths = [12, 10, 22, 12, 48, 16, 12, 50, 36, 36, 30]
    _style_header_row(ws_rtm, RTM_HEADERS, rtm_widths)

    fg_by_req: dict[str, FitGapItem] = {fg.citation.req_id: fg for fg in state.fit_gap}
    seen_req_ids: set[str] = set()

    row_num = 2
    for req in state.requirements:
        seen_req_ids.add(req.req_id)
        fg = fg_by_req.get(req.req_id)
        score_str = fg.score.value if fg is not None else FitScore.NEEDS_SME.value
        conf_val = round(fg.confidence, 2) if fg is not None else 0.0
        chunk_ids_str = ", ".join(fg.reference_chunk_ids) if fg is not None else ""
        arch_notes = fg.architect_notes if fg is not None else ""
        flag_str = _flags_for_req(req.req_id, state.traceability_flags)

        values = [
            req.req_id,
            req.page_ref,
            req.category,
            "Yes" if req.mandatory else "No",
            req.summary,
            score_str,
            conf_val,
            _format_vendor_notes(fg),
            chunk_ids_str,
            arch_notes,
            flag_str,
        ]
        ws_rtm.append(values)

        for col_idx in range(1, len(RTM_HEADERS) + 1):
            c = ws_rtm.cell(row=row_num, column=col_idx)
            c.font = _BOLD_FONT if col_idx == 1 else _BODY_FONT
            c.border = _CELL_BORDER
            c.alignment = Alignment(
                horizontal="center" if col_idx in {1, 2, 4, 6, 7} else "left",
                vertical="top",
                wrap_text=True,
            )

        score_cell = ws_rtm.cell(row=row_num, column=6)
        if score_str in _SCORE_STYLES:
            fill, font = _SCORE_STYLES[score_str]
            score_cell.fill = fill
            score_cell.font = font

        conf_cell = ws_rtm.cell(row=row_num, column=7)
        conf_cell.number_format = "0.00"
        row_num += 1

    # Append any orphan FitGapItems not in state.requirements so traceability audit is lossless.
    for fg in state.fit_gap:
        rid = fg.citation.req_id
        if rid in seen_req_ids:
            continue
        values = [
            rid,
            fg.citation.page_ref,
            "Unmapped",
            "No",
            fg.rationale,
            fg.score.value,
            round(fg.confidence, 2),
            _format_vendor_notes(fg),
            ", ".join(fg.reference_chunk_ids),
            fg.architect_notes,
            _flags_for_req(rid, state.traceability_flags) or "Unknown req_id",
        ]
        ws_rtm.append(values)
        for col_idx in range(1, len(RTM_HEADERS) + 1):
            c = ws_rtm.cell(row=row_num, column=col_idx)
            c.font = _BODY_FONT
            c.border = _CELL_BORDER
            c.alignment = Alignment(vertical="top", wrap_text=True)
        row_num += 1

    last_rtm_row = max(2, row_num - 1)
    ws_rtm.auto_filter.ref = f"A1:{get_column_letter(len(RTM_HEADERS))}{last_rtm_row}"

    # ------------------------------------------------------------------ 2. Risks
    ws_risks = wb.create_sheet(title="Risks")
    risk_headers = ["Risk ID", "Severity", "Category", "Citations", "Description", "Mitigation"]
    risk_widths = [12, 14, 30, 24, 52, 52]
    _style_header_row(ws_risks, risk_headers, risk_widths)

    r_row = 2
    for risk in state.risks:
        cit_str = ", ".join(f"{c.req_id} (p.{c.page_ref})" for c in risk.citations)
        ws_risks.append(
            [
                risk.risk_id,
                risk.severity.value,
                risk.category,
                cit_str,
                risk.description,
                risk.mitigation,
            ]
        )
        for col_idx in range(1, len(risk_headers) + 1):
            c = ws_risks.cell(row=r_row, column=col_idx)
            c.font = _BOLD_FONT if col_idx == 1 else _BODY_FONT
            c.border = _CELL_BORDER
            c.alignment = Alignment(
                horizontal="center" if col_idx in {1, 2} else "left",
                vertical="top",
                wrap_text=True,
            )
        sev_cell = ws_risks.cell(row=r_row, column=2)
        if risk.severity.value in _SEVERITY_STYLES:
            fill, font = _SEVERITY_STYLES[risk.severity.value]
            sev_cell.fill = fill
            sev_cell.font = font
        r_row += 1

    # ------------------------------------------------------------------ 3. Legend
    ws_legend = wb.create_sheet(title="Legend")
    legend_headers = ["Key / Score", "Definition & Guardrail Governance"]
    _style_header_row(ws_legend, legend_headers, [26, 86])

    legend_rows = [
        (
            FitScore.OUT_OF_BOX.value,
            "Standard COTS capability backed by retrieved banking-rag KB evidence.",
        ),
        (
            FitScore.CONFIG.value,
            "Achievable via platform parameterization, workflow rules, connector policies, or cloud region setup backed by KB evidence.",
        ),
        (
            FitScore.CUSTOM_BUILD.value,
            "Requires bespoke engineering (e.g., RBI EDPMS/IDPMS statutory adapters, legacy core connectors, data migration pipelines).",
        ),
        (
            FitScore.NEEDS_SME.value,
            "Needs SME Verification (no grounded KB evidence met threshold; Guardrail #2 forbids guessing vendor support).",
        ),
        (
            "HUMAN-ATTESTED:<approver>",
            "Recorded when a human architect overrides a score during the HITL checkpoint gate (Guardrail #4).",
        ),
        (
            "Metadata",
            f"RFP: {state.rfp_name} | Thread: {state.thread_id} | Approved: {state.human_approved} | Approver: {state.approver or 'N/A'}",
        ),
    ]
    for idx, (key_label, desc) in enumerate(legend_rows, start=2):
        ws_legend.append([key_label, desc])
        c1 = ws_legend.cell(row=idx, column=1)
        c2 = ws_legend.cell(row=idx, column=2)
        c1.font = _BOLD_FONT
        c2.font = _BODY_FONT
        c1.border = _CELL_BORDER
        c2.border = _CELL_BORDER
        c1.alignment = Alignment(vertical="top", wrap_text=True)
        c2.alignment = Alignment(vertical="top", wrap_text=True)
        if key_label in _SCORE_STYLES:
            fill, font = _SCORE_STYLES[key_label]
            c1.fill = fill
            c1.font = font

    wb.save(out_path)
    return out_path
