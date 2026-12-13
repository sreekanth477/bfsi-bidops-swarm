---
trigger: always_on
description: "Core BFSI domain invariants, traceability rules, and PII guardrails for BFSI BidOps Swarm."
---
# BFSI BidOps Domain Guardrails

1. **Strict Requirement Traceability:** Every Fit-Gap score, SAFe epic, effort estimate, and Red-Team risk MUST cite a valid `req_id` and `page_ref` extracted from the parsed RFP. Reject or flag any ungrounded claim.
2. **No Hallucinated Vendor Capabilities:** When evaluating Finastra, Temenos, Finacle, or AWS against RFP requirements, rely strictly on retrieved chunks from the `banking-rag` MCP server. If no chunk matches, mark the requirement `Needs SME Verification` instead of guessing.
3. **PII & Client Confidentiality:** Never send raw client names, account numbers, or commercial pricing tables to external LLM endpoints without running the masking pre-processor first. Never commit real client RFPs to Git.
4. **Human-in-the-Loop Gate:** The LangGraph workflow MUST pause at an interrupt checkpoint after Red-Team review so a human architect can inspect and edit the Fit-Gap matrix before generating `.xlsx` or `.docx` deliverables.
5. **Tiered Model Economics:** Use fast/lightweight models (e.g., Gemini Flash) for chunk classification and JSON extraction, and frontier reasoning models (e.g., Gemini Pro or Claude Sonnet) only for Fit-Gap scoring, SAFe estimation, and Red-Team critique.

## Enforcement Hints (for agents)
- Real client RFPs and generated deliverables live only in `data/private/` and `output/` (git-ignored). Only synthetic/sanitized fixtures may be placed in `data/samples/` or `tests/fixtures/`.
- Never add model API keys or `.env` files to version control.
- The `banking-rag` MCP server, masking pre-processor, and HITL interrupt checkpoint are design requirements; if they are not yet implemented, build them rather than bypassing them.
