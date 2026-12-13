"""Unit tests for Excel RTM and Word Executive Brief exporters (Red-Team Checklist #5)."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest
from docx import Document

from backend.exporters.proposal_docx import BRIEF_SECTIONS, write_brief
from backend.exporters.rtm_excel import RTM_HEADERS, write_rtm
from backend.graph.state import BidOpsState


def test_write_rtm_creates_expected_sheets_headers_rows_and_notes(
    sample_state: BidOpsState, tmp_path: Path
) -> None:
    out_file = tmp_path / "rtm_output.xlsx"
    returned_path = write_rtm(sample_state, out_file)
    assert returned_path == out_file
    assert out_file.is_file()

    wb = openpyxl.load_workbook(out_file)
    for sheet_name in ("RTM", "Risks", "Legend"):
        assert sheet_name in wb.sheetnames, f"Missing sheet {sheet_name!r} in workbook"

    ws = wb["RTM"]
    headers = [cell.value for cell in ws[1]]
    assert headers == RTM_HEADERS

    data_rows = [
        [cell.value for cell in row]
        for row in ws.iter_rows(min_row=2)
        if any(cell.value is not None for cell in row)
    ]
    assert len(data_rows) == len(sample_state.requirements)

    req_col = RTM_HEADERS.index("Req ID")
    notes_col = RTM_HEADERS.index("Architect Notes")
    score_col = RTM_HEADERS.index("Score")

    rows_by_req = {row[req_col]: row for row in data_rows}
    assert set(rows_by_req.keys()) == {r.req_id for r in sample_state.requirements}
    assert (
        rows_by_req["TF-003"][notes_col]
        == "Approved custom EDPMS microservice with 2-sprint compliance UAT buffer."
    )
    assert rows_by_req["TF-004"][score_col] == "Needs SME"


def test_write_brief_creates_sections_citations_and_zero_placeholders(
    sample_state: BidOpsState, tmp_path: Path
) -> None:
    out_file = tmp_path / "proposal_brief.docx"
    returned_path = write_brief(sample_state, out_file)
    assert returned_path == out_file
    assert out_file.is_file()

    doc = Document(str(out_file))
    paragraph_texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    all_paragraphs_joined = "\n".join(paragraph_texts)

    for section_title in BRIEF_SECTIONS:
        assert any(section_title in p for p in paragraph_texts), (
            f"Missing required section heading {section_title!r} in .docx"
        )

    assert doc.tables, "Expected tables (Build-vs-Buy, SAFe backlog, Risks) in .docx brief"
    table_headers: list[str] = []
    table_cells_text: list[str] = []
    for tbl in doc.tables:
        if tbl.rows:
            table_headers.extend(cell.text.strip() for cell in tbl.rows[0].cells)
        for row in tbl.rows:
            for cell in row.cells:
                if cell.text.strip():
                    table_cells_text.append(cell.text.strip())

    assert any(
        "citation" in h.lower() or "req id" in h.lower() for h in table_headers
    ), f"Expected explicit citation column in brief tables, got headers {table_headers}"
    joined_tables = "\n".join(table_cells_text)
    assert "TF-001" in joined_tables and "TF-003" in joined_tables

    full_text = f"{all_paragraphs_joined}\n{joined_tables}"
    for forbidden_token in ("{{", "}}", "TODO", "TBD"):
        assert forbidden_token not in full_text, (
            f"Placeholder token {forbidden_token!r} found in exported brief"
        )


@pytest.mark.parametrize("placeholder", ["TODO: complete later", "{{bank_name}}"])
def test_write_brief_rejects_placeholder_tokens(
    sample_state: BidOpsState, tmp_path: Path, placeholder: str
) -> None:
    assert sample_state.safe_plan is not None
    tainted_plan = sample_state.safe_plan.model_copy(
        update={"assumptions": [*sample_state.safe_plan.assumptions, f"Assumption {placeholder}"]}
    )
    tainted_state = sample_state.model_copy(update={"safe_plan": tainted_plan})

    with pytest.raises(ValueError):
        write_brief(tainted_state, tmp_path / "should_fail.docx")
