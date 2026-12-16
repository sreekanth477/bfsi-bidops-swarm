"""Local RFP document ingestion powered by Docling + PII masking.

Supports `.pdf`, `.docx`, and `.md` without sending raw document content off-machine.
"""

from __future__ import annotations

from io import BytesIO
import os
from pathlib import Path
import re
from typing import Any

from backend.graph.state import RfpChunk
from backend.masking import mask_chunks_with_stats

REPO_ROOT: Path = Path(__file__).resolve().parents[2]
SAMPLE_RFP_PATH: Path = REPO_ROOT / "knowledge_base" / "sample_rfp_trade_modernization.md"

_YAML_FRONT_MATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n?", re.DOTALL)
_MD_PAGE_MARKER_RE = re.compile(r"<!--\s*page\s*:\s*([A-Za-z0-9._-]+)\s*-->", re.IGNORECASE)
_PAGE_COL_NAMES: frozenset[str] = frozenset({"page", "page ref", "page_ref", "page no", "page number", "pg"})

# Lazy converter cache keyed by format mode ("light" for MD/DOCX, "pdf" when PDF is requested)
# so offline MD/DOCX parsing never initializes heavy PDF layout/OCR model pipelines.
_CONVERTERS: dict[str, Any] = {}


def _get_converter(need_pdf: bool) -> Any:
    key = "pdf" if need_pdf else "light"
    if key in _CONVERTERS:
        return _CONVERTERS[key]

    from docling.datamodel.base_models import InputFormat
    from docling.document_converter import DocumentConverter

    if need_pdf:
        allowed = [InputFormat.PDF, InputFormat.DOCX, InputFormat.MD]
    else:
        allowed = [InputFormat.DOCX, InputFormat.MD]

    converter = DocumentConverter(allowed_formats=allowed)
    _CONVERTERS[key] = converter
    return converter


def _clean_cell(val: Any) -> str:
    if val is None:
        return ""
    text = str(val).strip()
    if text.lower() == "nan":
        return ""
    return re.sub(r"\s+", " ", text)


def _join_header_parts(parts: list[str]) -> str:
    cleaned: list[str] = []
    for part in parts:
        c = _clean_cell(part)
        if c and not c.lower().startswith("unnamed:"):
            if not cleaned or cleaned[-1].lower() != c.lower():
                cleaned.append(c)
    return " / ".join(cleaned)


def _dedupe_columns(cols: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    result: list[str] = []
    for idx, col in enumerate(cols):
        base = col or f"Column_{idx + 1}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        result.append(base if count == 1 else f"{base} ({count})")
    return result


def _table_to_rows_and_text(table_item: Any, doc: Any) -> tuple[list[dict[str, str]], str]:
    """Extract table rows preserving merged headers, plus a clean pipe-table representation."""
    df = None
    try:
        df = table_item.export_to_dataframe(doc=doc)
    except TypeError:
        df = table_item.export_to_dataframe()
    except Exception:
        df = None

    if df is not None and not df.empty:
        import pandas as pd

        raw_matrix: list[list[str]] = [
            [_clean_cell(v) for v in row] for row in df.itertuples(index=False, name=None)
        ]

        if isinstance(df.columns, pd.MultiIndex):
            col_names = [
                _join_header_parts([str(level_val) for level_val in tup])
                for tup in df.columns.to_list()
            ]
        else:
            col_names = [_clean_cell(c) for c in df.columns.to_list()]
            # Detect horizontal merged group header in row 0 where sub-headers landed in first data row.
            non_empty = [c for c in col_names if c and not c.lower().startswith("unnamed:")]
            has_duplicate_headers = len(non_empty) != len(set(c.lower() for c in non_empty))
            has_unnamed = any(not c or c.lower().startswith("unnamed:") for c in col_names)
            if (has_duplicate_headers or has_unnamed) and len(raw_matrix) >= 2:
                sub_row = raw_matrix[0]
                if any(sub_row) and len(set(s.lower() for s in sub_row if s)) >= max(2, len(col_names) - 1):
                    col_names = [
                        _join_header_parts([parent, child])
                        for parent, child in zip(col_names, sub_row)
                    ]
                    raw_matrix = raw_matrix[1:]

        final_cols = _dedupe_columns(col_names)
        rows: list[dict[str, str]] = []
        for vals in raw_matrix:
            if not any(vals):
                continue
            row_dict = {col: (vals[i] if i < len(vals) else "") for i, col in enumerate(final_cols)}
            rows.append(row_dict)

        header_line = "| " + " | ".join(final_cols) + " |"
        sep_line = "| " + " | ".join("---" for _ in final_cols) + " |"
        body_lines = [
            "| " + " | ".join(r.get(c, "") for c in final_cols) + " |" for r in rows
        ]
        md_text = "\n".join([header_line, sep_line, *body_lines])
        return rows, md_text

    # Grid fallback if DataFrame export was empty or unavailable.
    grid = getattr(getattr(table_item, "data", None), "grid", None) or []
    if not grid:
        return [], ""

    str_grid = [[_clean_cell(getattr(cell, "text", "")) for cell in row] for row in grid]
    header_count = 1
    if len(str_grid) >= 2:
        row0 = str_grid[0]
        non_empty0 = [c for c in row0 if c]
        if len(non_empty0) != len(set(c.lower() for c in non_empty0)) and len(str_grid) >= 3:
            header_count = 2

    header_rows = str_grid[:header_count]
    num_cols = max((len(r) for r in str_grid), default=0)
    cols = _dedupe_columns(
        [
            _join_header_parts([hr[c] if c < len(hr) else "" for hr in header_rows])
            for c in range(num_cols)
        ]
    )
    rows = []
    for data_row in str_grid[header_count:]:
        if not any(data_row):
            continue
        rows.append({cols[c]: (data_row[c] if c < len(data_row) else "") for c in range(num_cols)})

    header_line = "| " + " | ".join(cols) + " |"
    sep_line = "| " + " | ".join("---" for _ in cols) + " |"
    body_lines = ["| " + " | ".join(r.get(c, "") for c in cols) + " |" for r in rows]
    return rows, "\n".join([header_line, sep_line, *body_lines])


def _extract_item_page_ref(item: Any, default_page: str) -> str:
    prov = getattr(item, "prov", None)
    if prov and len(prov) > 0:
        page_no = getattr(prov[0], "page_no", None)
        if page_no is not None and str(page_no).strip():
            return str(page_no).strip()
    return default_page


def _first_row_page_ref(rows: list[dict[str, str]]) -> str | None:
    if not rows:
        return None
    first = rows[0]
    for col_name, val in first.items():
        leaf = col_name.split("/")[-1].strip().lower()
        if leaf in _PAGE_COL_NAMES and val.strip():
            return val.strip()
    return None


def _extract_chunks_from_doc(
    doc: Any,
    *,
    default_page_ref: str,
    use_prov_page: bool,
    chunk_counter_start: int = 1,
) -> list[RfpChunk]:
    """Walk a DoclingDocument in reading order, grouping prose under headings and keeping tables intact."""
    from docling_core.types.doc import SectionHeaderItem, TableItem, TextItem, TitleItem

    chunks: list[RfpChunk] = []
    counter = chunk_counter_start
    current_section: str | None = None
    prose_lines: list[str] = []
    prose_page: str = default_page_ref

    def _flush_prose() -> None:
        nonlocal counter, prose_lines
        joined = "\n".join(line for line in prose_lines if line.strip()).strip()
        if joined:
            chunks.append(
                RfpChunk(
                    chunk_id=f"chunk-{counter:04d}",
                    text=joined,
                    page_ref=prose_page,
                    section=current_section,
                    is_table=False,
                    table_rows=None,
                )
            )
            counter += 1
        prose_lines = []

    for item, _level in doc.iterate_items():
        item_page = (
            _extract_item_page_ref(item, default_page_ref)
            if use_prov_page
            else default_page_ref
        )

        if isinstance(item, (TitleItem, SectionHeaderItem)):
            heading_text = (getattr(item, "text", "") or "").strip()
            if heading_text:
                _flush_prose()
                current_section = heading_text
                prose_page = item_page
                prose_lines.append(f"## {heading_text}")
            continue

        if isinstance(item, TableItem):
            _flush_prose()
            rows, md_text = _table_to_rows_and_text(item, doc)
            if md_text or rows:
                row_page = _first_row_page_ref(rows)
                # Explicit row "Page" column wins for row-level/table page attribution when present.
                effective_page = row_page if (row_page and not use_prov_page) else (row_page or item_page)
                chunks.append(
                    RfpChunk(
                        chunk_id=f"chunk-{counter:04d}",
                        text=md_text or "[EMPTY TABLE]",
                        page_ref=effective_page,
                        section=current_section,
                        is_table=True,
                        table_rows=rows,
                    )
                )
                counter += 1
            continue

        if isinstance(item, TextItem):
            txt = (getattr(item, "text", "") or "").strip()
            if not txt:
                continue
            if use_prov_page and prose_lines and item_page != prose_page:
                _flush_prose()
            if not prose_lines:
                prose_page = item_page
            prose_lines.append(txt)

    _flush_prose()
    return chunks


def _split_markdown_by_page(raw_md: str) -> list[tuple[str, str]]:
    """Split Markdown by `<!-- page: N -->` markers so page references survive Docling conversion."""
    cleaned = _YAML_FRONT_MATTER_RE.sub("", raw_md)
    parts = _MD_PAGE_MARKER_RE.split(cleaned)
    # re.split with 1 capturing group yields: [before, page1, seg1, page2, seg2, ...]
    segments: list[tuple[str, str]] = []
    if parts[0].strip():
        segments.append(("1", parts[0]))
    for idx in range(1, len(parts), 2):
        page_label = parts[idx].strip() or "1"
        seg_body = parts[idx + 1] if idx + 1 < len(parts) else ""
        if seg_body.strip():
            segments.append((page_label, seg_body))
    return segments


def _ingest_markdown(path: Path) -> list[RfpChunk]:
    from docling.datamodel.base_models import DocumentStream

    raw_md = path.read_text(encoding="utf-8")
    segments = _split_markdown_by_page(raw_md)
    if not segments:
        return []

    converter = _get_converter(need_pdf=False)
    all_chunks: list[RfpChunk] = []
    next_idx = 1
    carry_section: str | None = None

    for page_ref, seg_md in segments:
        stream = DocumentStream(
            name=f"{path.stem}_p{page_ref}.md",
            stream=BytesIO(seg_md.encode("utf-8")),
        )
        conv_res = converter.convert(stream)
        seg_chunks = _extract_chunks_from_doc(
            conv_res.document,
            default_page_ref=page_ref,
            use_prov_page=False,
            chunk_counter_start=next_idx,
        )
        for ch in seg_chunks:
            if ch.section is not None:
                carry_section = ch.section
            elif carry_section is not None:
                ch = ch.model_copy(update={"section": carry_section})
            all_chunks.append(ch)
        next_idx += len(seg_chunks)

    return all_chunks


def _max_rfp_pages() -> int:
    try:
        return max(1, int(os.getenv("MAX_RFP_PAGES", "150")))
    except ValueError:
        return 150


def _check_page_limit_and_warnings(
    raw_chunks: list[RfpChunk],
    suffix: str,
    doc: Any = None,
) -> list[str]:
    warnings: list[str] = []
    max_pages = _max_rfp_pages()

    pages_dict = getattr(doc, "pages", None) if doc is not None else None
    if isinstance(pages_dict, dict) and len(pages_dict) > max_pages:
        raise ValueError(
            f"RFP exceeds maximum allowed page limit ({len(pages_dict)} > {max_pages} pages per FR-01)."
        )

    numeric_pages = [
        int(ch.page_ref)
        for ch in raw_chunks
        if ch.page_ref and ch.page_ref.isdigit()
    ]
    if numeric_pages and max(numeric_pages) > max_pages:
        raise ValueError(
            f"RFP exceeds maximum allowed page limit ({max(numeric_pages)} > {max_pages} pages per FR-01)."
        )

    if suffix == ".pdf":
        page_count = len(pages_dict) if isinstance(pages_dict, dict) and pages_dict else max(numeric_pages or [1])
        total_chars = sum(len(ch.text.strip()) for ch in raw_chunks)
        has_tables = any(ch.is_table for ch in raw_chunks)
        if page_count > 0 and (total_chars / page_count) < 80:
            warnings.append(
                f"Low extracted text density ({total_chars // page_count} chars/page across {page_count} pages). "
                "PDF may be scanned; verify OCR table fidelity before approval."
            )
        if not has_tables:
            warnings.append(
                "No structured requirement tables detected in PDF; verify extracted requirements against original document."
            )

    return warnings


def ingest_document_with_metadata(
    path: Path,
    client_terms: list[str] | None = None,
) -> tuple[list[RfpChunk], dict[str, int], list[str]]:
    """Parse `.pdf`, `.docx`, or `.md` with Docling and return `(masked_chunks, redaction_counts, warnings)`."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"RFP document not found: {file_path}")

    suffix = file_path.suffix.lower()
    doc_obj: Any = None
    if suffix in {".md", ".markdown"}:
        raw_chunks = _ingest_markdown(file_path)
    elif suffix in {".docx", ".pdf"}:
        converter = _get_converter(need_pdf=(suffix == ".pdf"))
        conv_res = converter.convert(file_path)
        doc_obj = conv_res.document
        raw_chunks = _extract_chunks_from_doc(
            doc_obj,
            default_page_ref="1",
            use_prov_page=True,
            chunk_counter_start=1,
        )
    else:
        raise ValueError(f"Unsupported RFP format '{suffix}'. Expected .pdf, .docx, or .md")

    warnings = _check_page_limit_and_warnings(raw_chunks, suffix, doc=doc_obj)
    masked_chunks, redaction_counts = mask_chunks_with_stats(raw_chunks, client_terms=client_terms)
    return masked_chunks, redaction_counts, warnings


def ingest_document(
    path: Path,
    client_terms: list[str] | None = None,
) -> list[RfpChunk]:
    """Parse `.pdf`, `.docx`, or `.md` with Docling and return PII-masked `RfpChunk`s."""
    masked_chunks, _counts, _warnings = ingest_document_with_metadata(
        path,
        client_terms=client_terms,
    )
    return masked_chunks
