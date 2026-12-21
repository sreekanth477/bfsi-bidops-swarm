"""Excel (.xlsx) Pre-Bid Vendor Clarification Questions & Go/No-Go Scorecard exporter."""

from __future__ import annotations

from datetime import datetime, timezone
import math
from pathlib import Path
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from backend.graph.state import BidOpsState

CLARIFICATION_HEADERS: list[str] = [
    "Q-ID",
    "RFP Req ID",
    "Page Ref",
    "Category",
    "Priority",
    "Ambiguity / Gap Detected",
    "Proposed Question for Bank",
    "Impact on Scope / Pricing",
    "Bank Response",
    "Status",
]

_PLACEHOLDER_RE = re.compile(r"\{\{|\}\}|\bTODO\b|\bTBD\b|\blorem\s+ipsum\b", re.IGNORECASE)

_BANNER_FILL = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
_BANNER_FONT = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
_SUBHEADER_FILL = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
_HEADER_FILL = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_LABEL_FONT = Font(name="Calibri", size=10, bold=True, color="334155")
_VALUE_FONT = Font(name="Calibri", size=10, color="0F172A")
_BOLD_FONT = Font(name="Calibri", size=10, bold=True, color="0F172A")
_RESPONSE_FILL = PatternFill(start_color="FFFBEB", end_color="FFFBEB", fill_type="solid")

_THIN_SIDE = Side(style="thin", color="CBD5E1")
_CELL_BORDER = Border(left=_THIN_SIDE, right=_THIN_SIDE, top=_THIN_SIDE, bottom=_THIN_SIDE)

_PRIORITY_STYLES: dict[str, tuple[PatternFill, Font]] = {
    "Blocker": (
        PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="991B1B"),
    ),
    "High": (
        PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="92400E"),
    ),
    "Medium": (
        PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="1E40AF"),
    ),
}

_DECISION_STYLES: dict[str, tuple[PatternFill, Font, str]] = {
    "BID": (
        PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="166534"),
        "BID (Proceed)",
    ),
    "BID_WITH_PARTNER": (
        PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="92400E"),
        "BID WITH PARTNER",
    ),
    "NO_BID": (
        PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid"),
        Font(name="Calibri", size=10, bold=True, color="991B1B"),
        "NO-BID",
    ),
}

_COL_WIDTHS = [10, 13, 10, 22, 12, 36, 46, 36, 32, 16]


def _assert_no_placeholders(wb: Workbook) -> None:
    for sheet in wb.worksheets:
        for row in sheet.iter_rows(values_only=True):
            for val in row:
                if val is not None:
                    txt = str(val)
                    m = _PLACEHOLDER_RE.search(txt)
                    if m:
                        raise ValueError(
                            f"Clarifications workbook contains forbidden placeholder token '{m.group(0)}'"
                        )


def write_clarifications(state: BidOpsState, out: Path) -> Path:
    """Generate `prebid_clarifications.xlsx` with executive summary block + vendor Q&A matrix."""
    dest = Path(out)
    dest.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "Pre-Bid Clarifications"

    for col_idx, width in enumerate(_COL_WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    # Row 1: Title banner
    ws.merge_cells("A1:J1")
    banner = ws["A1"]
    banner.value = "BFSI BidOps Swarm — Pre-Bid Vendor Clarification Questions & Qualification Summary"
    banner.fill = _BANNER_FILL
    banner.font = _BANNER_FONT
    banner.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 28

    gng = state.go_no_go
    questions = state.clarification_questions
    blocker_count = sum(1 for q in questions if q.priority == "Blocker")
    gen_date = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    decision_raw = gng.decision if gng is not None else "BID"
    dec_fill, dec_font, dec_label = _DECISION_STYLES.get(
        decision_raw,
        _DECISION_STYLES["BID"],
    )
    score_str = f"{gng.composite_score:.1f} / 100 ({gng.estimated_effort_tier} Tier)" if gng else "N/A"
    exec_summary = gng.executive_rationale if gng else "Pre-bid qualification summary."

    # Rows 2-5: Executive summary block
    summary_pairs = [
        ("RFP Filename", state.rfp_name, "Go / No-Go Decision", dec_label),
        ("Generated Date", gen_date, "Composite Score", score_str),
        ("Total Questions", str(len(questions)), "Blocker Count", str(blocker_count)),
    ]
    for offset, (lbl_a, val_a, lbl_b, val_b) in enumerate(summary_pairs, start=2):
        ws.row_dimensions[offset].height = 20
        for col_i in range(1, 11):
            c = ws.cell(row=offset, column=col_i)
            c.fill = _SUBHEADER_FILL
            c.border = _CELL_BORDER
            c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

        ws.merge_cells(start_row=offset, start_column=1, end_row=offset, end_column=2)
        ws.merge_cells(start_row=offset, start_column=3, end_row=offset, end_column=5)
        ws.merge_cells(start_row=offset, start_column=6, end_row=offset, end_column=7)
        ws.merge_cells(start_row=offset, start_column=8, end_row=offset, end_column=10)

        ca_lbl = ws.cell(row=offset, column=1, value=lbl_a)
        ca_lbl.font = _LABEL_FONT
        ca_val = ws.cell(row=offset, column=3, value=val_a)
        ca_val.font = _VALUE_FONT

        cb_lbl = ws.cell(row=offset, column=6, value=lbl_b)
        cb_lbl.font = _LABEL_FONT
        cb_val = ws.cell(row=offset, column=8, value=val_b)
        cb_val.font = _BOLD_FONT
        if offset == 2:
            for col_d in range(8, 11):
                dc = ws.cell(row=offset, column=col_d)
                dc.fill = dec_fill
                dc.font = dec_font

    # Row 5: Executive rationale span
    ws.row_dimensions[5].height = 30
    for col_i in range(1, 11):
        c = ws.cell(row=5, column=col_i)
        c.fill = _SUBHEADER_FILL
        c.border = _CELL_BORDER
        c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.merge_cells("A5:B5")
    ws.merge_cells("C5:J5")
    ws.cell(row=5, column=1, value="Executive Rationale").font = _LABEL_FONT
    ws.cell(row=5, column=3, value=exec_summary).font = _VALUE_FONT

    # Row 6: Spacer
    ws.row_dimensions[6].height = 8

    # Row 7: Table headers
    header_row = 7
    ws.row_dimensions[header_row].height = 26
    for col_idx, title in enumerate(CLARIFICATION_HEADERS, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=title)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.border = _CELL_BORDER
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

    # Freeze pane below header row
    ws.freeze_panes = f"A{header_row + 1}"

    # Data rows
    for idx, q in enumerate(questions, start=header_row + 1):
        row_values = [
            q.q_id,
            q.req_id,
            q.page_ref,
            q.category,
            q.priority,
            q.ambiguity_detected,
            q.proposed_question,
            q.impact_if_unanswered,
            "",
            "",
        ]
        max_lines = 1
        for col_idx, val in enumerate(row_values, start=1):
            cell = ws.cell(row=idx, column=col_idx, value=val)
            cell.font = _BOLD_FONT if col_idx in (1, 2) else _VALUE_FONT
            cell.border = _CELL_BORDER
            cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

            if col_idx == 5 and q.priority in _PRIORITY_STYLES:
                p_fill, p_font = _PRIORITY_STYLES[q.priority]
                cell.fill = p_fill
                cell.font = p_font
                cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
            elif col_idx in (9, 10):
                cell.fill = _RESPONSE_FILL

            col_w = max(8, _COL_WIDTHS[col_idx - 1] - 2)
            text_len = len(str(val))
            if text_len > 0:
                est_lines = max(1, math.ceil(text_len / col_w))
                max_lines = max(max_lines, est_lines)

        ws.row_dimensions[idx].height = max(24, min(110, max_lines * 15 + 6))

    last_data_row = max(header_row + 1, header_row + len(questions))
    ws.auto_filter.ref = f"A{header_row}:J{last_data_row}"

    # Sheet 2: Go / No-Go Scorecard breakdown
    ws_gng = wb.create_sheet(title="Go-No-Go Scorecard")
    scorecard_headers = ["Dimension", "Score (0-100)", "Weight", "Weighted Contribution", "Evidence Req IDs", "Rationale"]
    scorecard_widths = [26, 15, 12, 22, 24, 64]
    ws_gng.row_dimensions[1].height = 24
    for col_idx, (h, w) in enumerate(zip(scorecard_headers, scorecard_widths), start=1):
        c = ws_gng.cell(row=1, column=col_idx, value=h)
        c.fill = _HEADER_FILL
        c.font = _HEADER_FONT
        c.border = _CELL_BORDER
        c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws_gng.column_dimensions[get_column_letter(col_idx)].width = w
    ws_gng.freeze_panes = "A2"

    if gng is not None:
        for r_idx, dim in enumerate(gng.dimensions, start=2):
            contrib = round(dim.score * dim.weight, 2)
            vals = [
                dim.name,
                dim.score,
                f"{int(round(dim.weight * 100))}%",
                contrib,
                ", ".join(dim.evidence_refs),
                dim.rationale,
            ]
            for c_idx, v in enumerate(vals, start=1):
                cell = ws_gng.cell(row=r_idx, column=c_idx, value=v)
                cell.font = _BOLD_FONT if c_idx == 1 else _VALUE_FONT
                cell.border = _CELL_BORDER
                cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            ws_gng.row_dimensions[r_idx].height = 32

        if gng.mandatory_blockers:
            b_start = len(gng.dimensions) + 3
            ws_gng.cell(row=b_start, column=1, value="Mandatory Blockers").font = _LABEL_FONT
            for offset, blk in enumerate(gng.mandatory_blockers, start=1):
                bc = ws_gng.cell(row=b_start + offset, column=1, value=f"• {blk}")
                bc.font = _PRIORITY_STYLES["Blocker"][1]

    _assert_no_placeholders(wb)
    wb.save(dest)
    return dest
