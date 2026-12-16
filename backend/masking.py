"""PII & client-confidentiality masking pre-processor (Guardrail #3).

All text sent to an LLM must be wrapped in `MaskedText`, produced solely by `scrub()`.
`mask_chunks()` scrubs parsed RFP chunks and redacts commercial pricing tables in full.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Iterable

from backend.graph.state import RfpChunk, VENDORS

logger = logging.getLogger(__name__)
PRICING_REDACTED = "[PRICING TABLE REDACTED]"

# Vendor / regulator / standards tokens that must never be mistaken for a client name.
_PROTECTED_ENTITIES: frozenset[str] = frozenset(
    {
        *(v.lower() for v in VENDORS),
        "rbi",
        "reserve bank",
        "reserve bank of india",
        "swift",
        "npci",
        "sebi",
        "irdai",
        "fiu-ind",
        "ckycr",
        "world bank",
        "european central bank",
    }
)

# Structured identifier patterns.
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")

# Context-labelled Account / Aadhaar / Phone patterns (horizontal whitespace only within numbers).
_LABELLED_ACCOUNT_RE = re.compile(
    r"(?i)(\b(?:a/c|acct|account)(?:[ \t]*(?:no\.?|number|id|#))?[ \t]*[:=-]?[ \t]*)"
    r"([0-9][0-9 -]{7,20}[0-9])\b"
)
_LABELLED_AADHAAR_RE = re.compile(
    r"(?i)(\baadhaar(?:[ \t]*(?:no\.?|number|id|#))?[ \t]*[:=-]?[ \t]*)"
    r"(\d{4}[ \t-]?\d{4}[ \t-]?\d{4})\b"
)
_LABELLED_PHONE_RE = re.compile(
    r"(?i)(\b(?:phone|mobile|tel|telephone|contact|cell)(?:[ \t]*(?:no\.?|number|#))?[ \t]*[:=-]?[ \t]*)"
    r"((?:\+91[ \t.-]?|0)?[6-9]\d{4}[ \t.-]?\d{5})\b"
)

# Unlabelled formatted Aadhaar (4-4-4 digits with space or hyphen, not inside UUID/alphanum).
_FORMATTED_AADHAAR_RE = re.compile(
    r"(?<![0-9A-Za-z_-])(?<!\d\.)[2-9]\d{3}[ -]\d{4}[ -]\d{4}(?![0-9A-Za-z_-])(?!\.\d)"
)

# Indian phone numbers (+91 mobile/landline, 0-prefixed mobile, or 5-5 spaced mobile).
_PLUS91_MOBILE_RE = re.compile(
    r"(?<![0-9A-Za-z_-])(?:\+91[ \t.-]?)[6-9]\d{4}[ \t.-]?\d{5}(?![0-9A-Za-z_-])(?!\.\d)"
)
_PLUS91_LANDLINE_RE = re.compile(
    r"(?<![0-9A-Za-z_-])(?:\+91[ \t.-]?)\d{2,4}[ \t.-]\d{6,8}(?![0-9A-Za-z_-])(?!\.\d)"
)
_ZERO_MOBILE_RE = re.compile(
    r"(?<![0-9A-Za-z_-])(?<!\d\.)0[6-9]\d{4}[ \t.-]?\d{5}(?![0-9A-Za-z_-])(?!\.\d)"
)
_SPACED_MOBILE_RE = re.compile(
    r"(?<![0-9A-Za-z_-])(?<!\d\.)[6-9]\d{4}[ -]\d{5}(?![0-9A-Za-z_-])(?!\.\d)"
)

# Standalone 9-18 digit runs (account numbers). Lookarounds prevent matching floats, UUIDs, req IDs, ISO codes.
_BARE_ACCOUNT_RE = re.compile(
    r"(?<![0-9A-Za-z_-])(?<!\d\.)\d{9,18}(?![0-9A-Za-z_-])(?!\.\d)"
)

# Heuristic bank / client entity patterns (horizontal whitespace only so headings never merge across newlines).
_BANK_ENTITY_RE = re.compile(
    r"\b([A-Z][A-Za-z&']+(?:[ \t]+[A-Z][A-Za-z&']+){0,4}[ \t]+Bank)"
    r"(?:[ \t]+(?:Ltd\.?|Limited|PLC|N\.A\.|Corp\.?|Corporation))(?=\W|$)"
)
_BANK_XYZ_RE = re.compile(r"\bBank[ \t]+XYZ\b", re.IGNORECASE)
_CLIENT_LINE_RE = re.compile(
    r"(?im)^[ \t>*#-]*\*?\*?(?:issuing[ \t]+client|client[ \t]+name|client|issuing[ \t]+bank|purchaser)\*?\*?[ \t]*:[ \t]*"
    r"\*?\*?([A-Z][A-Za-z0-9 &.,'()-]{2,70}?)\*?\*?(?:[ \t]*(?:[—–]| - ).*)?[ \t]*$"
)

# Pricing table detection on column headers ONLY (never on general requirement descriptions).
_PRICING_HEADER_RE = re.compile(
    r"\b(?:price|pricing|cost|costs|fee|fees|inr|usd|eur|gbp|amount|rate|rates|"
    r"tariff|commercials?|total\s+value|license\s+charge|royalty)\b|[₹$€£]",
    re.IGNORECASE,
)

# Markdown pipe-table block detector for non-table text chunks containing embedded pricing tables.
_MD_TABLE_BLOCK_RE = re.compile(
    r"(?m)(^[ \t]*\|.+\|[ \t]*\r?\n[ \t]*\|[\s:|-]+\|[ \t]*(?:\r?\n[ \t]*\|.+\|[ \t]*)+)"
)


class MaskedText(str):
    """Marker `str` subclass proving text passed through `scrub()` (Guardrail #3)."""

    __slots__ = ()


def _collect_env_client_terms() -> list[str]:
    raw = os.getenv("CLIENT_TERMS", "")
    if not raw.strip():
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def detect_client_terms(texts: Iterable[str]) -> list[str]:
    """Auto-detect explicit client labels and corporate bank legal names from RFP text."""
    detected: list[str] = []
    seen: set[str] = set()

    def _add(candidate: str) -> None:
        cleaned = candidate.strip(" \t\r\n.,;:*\"'()[]{}")
        if len(cleaned) < 3:
            return
        low = cleaned.lower()
        if low in _PROTECTED_ENTITIES or low.startswith("[client]"):
            return
        if low not in seen:
            seen.add(low)
            detected.append(cleaned)

    for text in texts:
        if not text:
            continue
        for match in _CLIENT_LINE_RE.finditer(text):
            val = match.group(1).strip()
            # Drop parenthetical ticker/alias suffix while adding both full and base forms.
            _add(val)
            base_no_paren = re.sub(r"\s*\([^)]*\)\s*$", "", val).strip()
            if base_no_paren != val:
                _add(base_no_paren)
            m_bank = _BANK_ENTITY_RE.search(base_no_paren)
            if m_bank:
                _add(m_bank.group(0))
                _add(m_bank.group(1))

        for match in _BANK_ENTITY_RE.finditer(text):
            full_name = match.group(0)
            short_bank = match.group(1)
            if short_bank.lower() not in _PROTECTED_ENTITIES:
                _add(full_name)
                _add(short_bank)

        for match in _BANK_XYZ_RE.finditer(text):
            _add(match.group(0))

    return detected


def _compile_client_pattern(terms: list[str]) -> re.Pattern[str] | None:
    unique: dict[str, str] = {}
    for term in terms:
        cleaned = term.strip()
        if not cleaned:
            continue
        low = cleaned.lower()
        if low in _PROTECTED_ENTITIES:
            continue
        unique.setdefault(low, cleaned)

    if not unique:
        return None

    # Longest terms first so "Bharat Mercantile Bank Ltd" masks cleanly before "Bharat Mercantile Bank".
    ordered = sorted(unique.values(), key=len, reverse=True)
    parts: list[str] = []
    for term in ordered:
        escaped = re.escape(term)
        prefix = r"(?<!\w)" if term[0].isalnum() else ""
        suffix = r"(?!\w)" if term[-1].isalnum() else ""
        parts.append(f"{prefix}{escaped}{suffix}")
    return re.compile("|".join(parts), re.IGNORECASE)


def scrub_with_stats(
    text: str,
    client_terms: list[str] | None = None,
) -> tuple[MaskedText, dict[str, int]]:
    """Scrub PII, banking identifiers, and client names, returning `(MaskedText, counts)`."""
    counts: dict[str, int] = {}
    if not text:
        return MaskedText(""), counts

    def _sub(pattern: re.Pattern[str], repl: str, value: str, bucket: str) -> str:
        new_val, n = pattern.subn(repl, value)
        if n:
            counts[bucket] = counts.get(bucket, 0) + n
        return new_val

    effective_terms: list[str] = []
    if client_terms:
        effective_terms.extend(client_terms)
    effective_terms.extend(_collect_env_client_terms())
    effective_terms.extend(detect_client_terms([text]))

    out = str(text)

    # 1. Structured alphanumeric identifiers first (prevents partial client/digit collisions).
    out = _sub(_EMAIL_RE, "[EMAIL]", out, "emails")
    out = _sub(_IFSC_RE, "[IFSC]", out, "ifsc")
    out = _sub(_PAN_RE, "[PAN]", out, "pan")

    # 2. Context-labelled identifiers.
    out = _sub(_LABELLED_ACCOUNT_RE, r"\1[ACCOUNT]", out, "accounts")
    out = _sub(_LABELLED_AADHAAR_RE, r"\1[AADHAAR]", out, "aadhaar")
    out = _sub(_LABELLED_PHONE_RE, r"\1[PHONE]", out, "phones")

    # 3. Formatted Aadhaar & phone numbers.
    out = _sub(_FORMATTED_AADHAAR_RE, "[AADHAAR]", out, "aadhaar")
    out = _sub(_PLUS91_MOBILE_RE, "[PHONE]", out, "phones")
    out = _sub(_PLUS91_LANDLINE_RE, "[PHONE]", out, "phones")
    out = _sub(_ZERO_MOBILE_RE, "[PHONE]", out, "phones")
    out = _sub(_SPACED_MOBILE_RE, "[PHONE]", out, "phones")

    # 4. Standalone 9-18 digit runs (bank account numbers).
    out = _sub(_BARE_ACCOUNT_RE, "[ACCOUNT]", out, "accounts")

    # 5. Client terms (explicit + env + heuristic corporate bank entities).
    client_re = _compile_client_pattern(effective_terms)
    if client_re is not None:
        out = _sub(client_re, "[CLIENT]", out, "client_terms")

    return MaskedText(out), counts


def scrub(text: str, client_terms: list[str] | None = None) -> MaskedText:
    """Scrub PII, banking identifiers, and client names, returning `MaskedText`."""
    masked, _ = scrub_with_stats(text, client_terms=client_terms)
    return masked


def _headers_indicate_pricing(headers: Iterable[str]) -> bool:
    for header in headers:
        if header and _PRICING_HEADER_RE.search(header):
            return True
    return False


def _extract_md_table_headers(table_text: str) -> list[str]:
    for line in table_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if cells and not all(set(c) <= {":", "-", " "} for c in cells):
                return cells
    return []


def _is_pricing_table_chunk(chunk: RfpChunk) -> bool:
    if chunk.table_rows:
        headers: list[str] = []
        for row in chunk.table_rows[:2]:
            headers.extend(row.keys())
        if _headers_indicate_pricing(headers):
            return True
    if chunk.is_table:
        md_headers = _extract_md_table_headers(chunk.text)
        if _headers_indicate_pricing(md_headers):
            return True
    return False


def _redact_embedded_pricing_md_tables(text: str) -> tuple[str, int]:
    redacted = 0

    def _replace(match: re.Match[str]) -> str:
        nonlocal redacted
        block = match.group(1)
        headers = _extract_md_table_headers(block)
        if _headers_indicate_pricing(headers):
            redacted += 1
            return PRICING_REDACTED
        return block

    return _MD_TABLE_BLOCK_RE.sub(_replace, text), redacted


def _merge_counts(target: dict[str, int], delta: dict[str, int]) -> None:
    for k, v in delta.items():
        if v:
            target[k] = target.get(k, 0) + v


def mask_chunks_with_stats(
    chunks: list[RfpChunk],
    client_terms: list[str] | None = None,
) -> tuple[list[RfpChunk], dict[str, int]]:
    """Scrub all chunks, redact commercial pricing tables, and log entity counts (Guardrail #3)."""
    totals: dict[str, int] = {}
    if not chunks:
        return [], totals

    # Collect document-wide client terms so a client named on page 1 is masked on all pages.
    merged_terms: list[str] = []
    if client_terms:
        merged_terms.extend(client_terms)
    merged_terms.extend(_collect_env_client_terms())
    merged_terms.extend(detect_client_terms(c.text for c in chunks))

    masked: list[RfpChunk] = []
    for chunk in chunks:
        if chunk.section is not None:
            scrubbed_sec_val, sec_counts = scrub_with_stats(chunk.section, merged_terms)
            scrubbed_section: str | None = str(scrubbed_sec_val)
            _merge_counts(totals, sec_counts)
        else:
            scrubbed_section = None

        if _is_pricing_table_chunk(chunk):
            totals["pricing_tables"] = totals.get("pricing_tables", 0) + 1
            masked.append(
                chunk.model_copy(
                    update={
                        "text": PRICING_REDACTED,
                        "section": scrubbed_section,
                        "table_rows": [] if chunk.is_table else None,
                    }
                )
            )
            continue

        text_after_tables, table_redactions = _redact_embedded_pricing_md_tables(chunk.text)
        if table_redactions:
            totals["pricing_tables"] = totals.get("pricing_tables", 0) + table_redactions

        scrubbed_text_val, text_counts = scrub_with_stats(text_after_tables, merged_terms)
        _merge_counts(totals, text_counts)
        scrubbed_text = str(scrubbed_text_val)

        scrubbed_rows: list[dict[str, str]] | None = None
        if chunk.table_rows is not None:
            scrubbed_rows = []
            for row in chunk.table_rows:
                clean_row: dict[str, str] = {}
                for k, v in row.items():
                    sk, _ = scrub_with_stats(str(k), merged_terms)
                    sv, vc = scrub_with_stats(str(v), merged_terms)
                    _merge_counts(totals, vc)
                    clean_row[str(sk)] = str(sv)
                scrubbed_rows.append(clean_row)

        masked.append(
            chunk.model_copy(
                update={
                    "text": scrubbed_text,
                    "section": scrubbed_section,
                    "table_rows": scrubbed_rows,
                }
            )
        )

    total_redactions = sum(totals.values())
    logger.info(
        "PII scrubber processed %d chunks with %d total redactions: %s",
        len(masked),
        total_redactions,
        totals,
    )
    return masked, totals


def mask_chunks(
    chunks: list[RfpChunk],
    client_terms: list[str] | None = None,
) -> list[RfpChunk]:
    """Scrub all chunks and redact commercial pricing tables (Guardrail #3)."""
    masked, _ = mask_chunks_with_stats(chunks, client_terms=client_terms)
    return masked
