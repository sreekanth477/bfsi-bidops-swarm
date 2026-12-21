"""Tiered LLM router with MaskedText PII gate and deterministic offline MockLLM.

Enforces:
- Guardrail #3: `generate()` rejects any prompt that is not an instance of `MaskedText`.
- Guardrail #5: explicit `"fast"` vs `"reasoning"` model tiering.
"""

from __future__ import annotations

import math
import os
import re
import threading
from typing import Any, Literal, Protocol, TypeVar

from pydantic import BaseModel

from backend.graph.state import (
    BidQualificationOutput,
    Citation,
    ClarificationQuestion,
    Epic,
    FitGapAssessment,
    FitScore,
    GoNoGoAssessment,
    GoNoGoDimension,
    RedTeamReport,
    RequirementItem,
    RequirementList,
    RiskItem,
    SafePlan,
    Severity,
    UserStory,
    VENDORS,
)
from backend.masking import MaskedText

T = TypeVar("T", bound=BaseModel)
ModelTier = Literal["fast", "reasoning"]

_PROMPT_REQ_RE = re.compile(r"\b([A-Z]{2,5}-\d{2,4})\b")


class LLMBackend(Protocol):
    def complete(
        self,
        *,
        model: str,
        tier: ModelTier,
        prompt: MaskedText,
        schema: type[T],
        task: str,
        context: dict[str, Any] | None = None,
    ) -> T: ...


class GeminiLLM:
    """Google GenAI structured-output backend."""

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or os.getenv("GEMINI_API_KEY", "")

    def complete(
        self,
        *,
        model: str,
        tier: ModelTier,
        prompt: MaskedText,
        schema: type[T],
        task: str,
        context: dict[str, Any] | None = None,
    ) -> T:
        if not self._api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is required when MOCK_LLM=false. Set GEMINI_API_KEY in .env."
            )
        if not model or model.startswith("<"):
            raise RuntimeError(
                f"Valid Gemini model ID required for tier '{tier}' (got '{model}')."
            )

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self._api_key)
        response = client.models.generate_content(
            model=model,
            contents=str(prompt),
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.1,
            ),
        )
        raw_json = response.text or "{}"
        usage_meta = getattr(response, "usage_metadata", None)
        if usage_meta is not None:
            _record_thread_usage(
                tier=tier,
                prompt_tokens=int(getattr(usage_meta, "prompt_token_count", 0) or 0),
                completion_tokens=int(getattr(usage_meta, "candidates_token_count", 0) or 0),
                mock=False,
            )
        return schema.model_validate_json(raw_json)


_usage_local = threading.local()

# Indicative per-1M token pricing (USD) for unit-economics estimation (PRD Section 2.3).
_TIER_RATES_PER_M: dict[ModelTier, tuple[float, float]] = {
    "fast": (0.15, 0.60),
    "reasoning": (1.25, 5.00),
}


def _record_thread_usage(
    *,
    tier: ModelTier,
    prompt_tokens: int,
    completion_tokens: int,
    mock: bool,
) -> None:
    acc: dict[str, Any] | None = getattr(_usage_local, "acc", None)
    if acc is None:
        return
    acc["prompt_tokens"] += prompt_tokens
    acc["completion_tokens"] += completion_tokens
    acc["calls"] += 1
    by_tier = acc["by_tier"].setdefault(tier, {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0})
    by_tier["prompt_tokens"] += prompt_tokens
    by_tier["completion_tokens"] += completion_tokens
    by_tier["calls"] += 1
    if not mock:
        in_rate, out_rate = _TIER_RATES_PER_M[tier]
        acc["estimated_usd"] = round(
            acc["estimated_usd"]
            + (prompt_tokens / 1_000_000) * in_rate
            + (completion_tokens / 1_000_000) * out_rate,
            6,
        )


def start_usage_tracking() -> None:
    _usage_local.acc = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "calls": 0,
        "estimated_usd": 0.0,
        "by_tier": {},
    }


def snapshot_usage() -> dict[str, Any]:
    acc: dict[str, Any] | None = getattr(_usage_local, "acc", None)
    if acc is None:
        return {}
    return {
        "prompt_tokens": acc["prompt_tokens"],
        "completion_tokens": acc["completion_tokens"],
        "calls": acc["calls"],
        "estimated_usd": round(float(acc["estimated_usd"]), 6),
        "by_tier": {k: dict(v) for k, v in acc["by_tier"].items()},
    }


class MockLLM:
    """Deterministic, offline BFSI-aware LLM backend used when `MOCK_LLM=true`."""

    def complete(
        self,
        *,
        model: str,
        tier: ModelTier,
        prompt: MaskedText,
        schema: type[T],
        task: str,
        context: dict[str, Any] | None = None,
    ) -> T:
        ctx = context or {}
        if schema is RequirementList or task == "decompose":
            return self._decompose(prompt, ctx)  # type: ignore[return-value]
        if schema is BidQualificationOutput or task == "qualify":
            return self._qualify(prompt, ctx)  # type: ignore[return-value]
        if schema is FitGapAssessment or task == "fit_gap":
            return self._fit_gap(prompt, ctx)  # type: ignore[return-value]
        if schema is SafePlan or task == "safe":
            return self._safe_plan(prompt, ctx)  # type: ignore[return-value]
        if schema is RedTeamReport or task == "red_team":
            return self._red_team(prompt, ctx)  # type: ignore[return-value]
        return schema.model_validate({})

    # ------------------------------------------------------------------ tasks

    def _decompose(self, prompt: MaskedText, ctx: dict[str, Any]) -> RequirementList:
        det_raw = ctx.get("deterministic") or []
        if det_raw:
            reqs = [RequirementItem.model_validate(r) for r in det_raw]
            return RequirementList(requirements=reqs)

        # Fallback: extract any REQ_ID mentions from chunks or prompt text.
        found: list[RequirementItem] = []
        seen: set[str] = set()
        chunks = ctx.get("chunks") or []
        for ch in chunks:
            page_ref = str(ch.get("page_ref") or "1")
            section = str(ch.get("section") or "General")
            for line in str(ch.get("text") or "").splitlines():
                m = _PROMPT_REQ_RE.search(line)
                if m and m.group(1) not in seen:
                    rid = m.group(1)
                    seen.add(rid)
                    summary = line.strip(" |-:\t") or f"Requirement {rid}"
                    mandatory = any(
                        tok in line.lower() for tok in ("mandatory", "must", "shall", "yes")
                    )
                    found.append(
                        RequirementItem(
                            req_id=rid,
                            category=section,
                            mandatory=mandatory,
                            summary=summary,
                            page_ref=page_ref,
                        )
                    )

        if not found:
            for line in str(prompt).splitlines():
                m = _PROMPT_REQ_RE.search(line)
                if m and m.group(1) not in seen:
                    rid = m.group(1)
                    seen.add(rid)
                    found.append(
                        RequirementItem(
                            req_id=rid,
                            category="Trade Finance",
                            mandatory=True,
                            summary=line.strip() or f"Requirement {rid}",
                            page_ref="1",
                        )
                    )

        return RequirementList(requirements=found)

    def _qualify(self, prompt: MaskedText, ctx: dict[str, Any]) -> BidQualificationOutput:
        raw_reqs = ctx.get("requirements") or []
        reqs = [RequirementItem.model_validate(r) for r in raw_reqs]
        if not reqs:
            reqs = [
                RequirementItem(
                    req_id="TF-001",
                    category="Trade Finance",
                    mandatory=True,
                    summary="Core trade finance platform baseline",
                    page_ref="1",
                )
            ]

        def _find_reqs(keywords: tuple[str, ...], fallback_idx: int = 0) -> list[RequirementItem]:
            matched = [
                r
                for r in reqs
                if any(kw in f"{r.category} {r.summary}".lower() for kw in keywords)
            ]
            if matched:
                return matched
            return [reqs[min(fallback_idx, len(reqs) - 1)]]

        blob = (" ".join(f"{r.category} {r.summary}" for r in reqs) + " " + str(prompt)).lower()
        is_no_bid = any(
            trig in blob
            for trig in (
                "no_bid_trigger",
                "no-bid-trigger",
                "unlicensed crypto custody",
                "offshore-only data residency prohibiting india",
                "zero cots allowed full mainframe assembler",
            )
        )

        r_trade = _find_reqs(("letter of credit", "lc", "guarantee", "bg", "collection", "scf"), 0)
        r_reg = _find_reqs(("edpms", "idpms", "residency", "localization", "localisation", "kyc", "aml", "sanctions"), min(1, len(reqs) - 1))
        r_iso = _find_reqs(("iso 20022", "pacs", "camt", "swift", "mt700", "cbpr"), min(2, len(reqs) - 1))
        r_api_dr = _find_reqs(("open api", "fapi", "oauth", "rpo", "rto", "disaster recovery", "audit", "encryption"), min(3, len(reqs) - 1))
        r_mig_cbs = _find_reqs(("migration", "core banking", "cbs", "legacy", "cutover"), len(reqs) - 1)

        if is_no_bid:
            blocker_req = reqs[0]
            dims = [
                GoNoGoDimension(
                    name="Domain Fit",
                    score=25,
                    weight=0.25,
                    rationale=f"Mandatory scope in {blocker_req.req_id} conflicts with approved BFSI product and risk appetite.",
                    evidence_refs=[r.req_id for r in r_trade[:2]],
                ),
                GoNoGoDimension(
                    name="Regulatory Feasibility",
                    score=15,
                    weight=0.25,
                    rationale=f"Unresolvable regulatory compliance conflict detected in {r_reg[0].req_id} (p.{r_reg[0].page_ref}).",
                    evidence_refs=[r.req_id for r in r_reg[:2]],
                ),
                GoNoGoDimension(
                    name="COTS Coverage",
                    score=20,
                    weight=0.20,
                    rationale="Standard COTS banking platforms (Finastra, Temenos, Finacle) lack baseline coverage for requested mandate.",
                    evidence_refs=[r.req_id for r in r_trade[:1]],
                ),
                GoNoGoDimension(
                    name="Timeline Realism",
                    score=30,
                    weight=0.15,
                    rationale="Bespoke greenfield build and regulatory approvals cannot meet stated cutover window.",
                    evidence_refs=[r.req_id for r in r_mig_cbs[:1]],
                ),
                GoNoGoDimension(
                    name="Delivery Risk",
                    score=20,
                    weight=0.15,
                    rationale="High commercial and statutory penalty exposure without defensible COTS baseline.",
                    evidence_refs=[r.req_id for r in r_mig_cbs[:1]],
                ),
            ]
            comp = round(sum(d.score * d.weight for d in dims), 1)
            gng = GoNoGoAssessment(
                decision="NO_BID",
                composite_score=comp,
                dimensions=dims,
                mandatory_blockers=[
                    f"{blocker_req.req_id} (p.{blocker_req.page_ref}): Mandatory non-compliant / out-of-appetite scope blocks bid progression."
                ],
                executive_rationale=(
                    f"Recommend NO-BID (composite {comp}/100): mandatory blocker in {blocker_req.req_id} "
                    "falls outside regulatory/COTS feasibility thresholds."
                ),
                estimated_effort_tier="Mega",
            )
        else:
            has_edpms_or_legacy = any(
                k in blob for k in ("edpms", "idpms", "migration", "core banking", "cbs", "fiu-ind")
            )
            decision = "BID_WITH_PARTNER" if has_edpms_or_legacy else "BID"
            dims = [
                GoNoGoDimension(
                    name="Domain Fit",
                    score=88,
                    weight=0.25,
                    rationale=(
                        "Core documentary trade instruments (UCP 600 LCs, URDG 758 BGs, URC 522 collections, SCF) "
                        "align directly with tier-1 COTS trade finance accelerators."
                    ),
                    evidence_refs=[r.req_id for r in r_trade[:3]],
                ),
                GoNoGoDimension(
                    name="Regulatory Feasibility",
                    score=76,
                    weight=0.25,
                    rationale=(
                        "RBI 2018 India data residency, CKYCR/sanctions, and 10-year audit mandates are feasible in "
                        "AWS Mumbai/Hyderabad, while EDPMS/IDPMS XML knock-off requires localized SI adapter build."
                    ),
                    evidence_refs=[r.req_id for r in r_reg[:3]],
                ),
                GoNoGoDimension(
                    name="COTS Coverage",
                    score=80,
                    weight=0.20,
                    rationale=(
                        "~67% of requirements map to Out-of-Box or Configurable capabilities across Finastra, Temenos, "
                        "Finacle, and AWS; statutory feeds and legacy migration require custom connectors."
                    ),
                    evidence_refs=[r.req_id for r in (r_trade[:1] + r_iso[:1] + r_api_dr[:1])],
                ),
                GoNoGoDimension(
                    name="Timeline Realism",
                    score=72,
                    weight=0.15,
                    rationale=(
                        "3-PI SAFe roadmap (~16 sprints) is achievable provided 2 UAT waves and 2 weekend cutover "
                        "dress rehearsals are ring-fenced with frozen legacy CBS interface specs."
                    ),
                    evidence_refs=[r.req_id for r in r_mig_cbs[:2]],
                ),
                GoNoGoDimension(
                    name="Delivery Risk",
                    score=70,
                    weight=0.15,
                    rationale=(
                        "Primary delivery risk sits in penny-reconciled migration of unliquidated EDPMS/IDPMS bills "
                        "and real-time CBS limit/GL integration latency."
                    ),
                    evidence_refs=[r.req_id for r in r_mig_cbs[:2]],
                ),
            ]
            comp = round(sum(d.score * d.weight for d in dims), 1)
            effort_tier = "Large" if len(reqs) >= 10 else "Medium"
            gng = GoNoGoAssessment(
                decision=decision,  # type: ignore[arg-type]
                composite_score=comp,
                dimensions=dims,
                mandatory_blockers=[],
                executive_rationale=(
                    f"Recommend {decision.replace('_', ' ')} (composite {comp}/100): strong COTS core coverage for "
                    "documentary trade and ISO 20022 coexistence, paired with an India SI localization partner for "
                    "RBI EDPMS/IDPMS statutory adapters and reconciled legacy CBS migration."
                ),
                estimated_effort_tier=effort_tier,  # type: ignore[arg-type]
            )

        # Build 6-7 grounded pre-bid clarification questions mapped strictly to parsed (req_id, page_ref).
        q_specs: list[tuple[RequirementItem, str, str, str, str]] = [
            (
                r_trade[0],
                "High",
                "Peak daily LC/BG issuance volumes, concurrent trade operations users, and document page counts for OCR/workflow sizing are unspecified.",
                "Please confirm peak hourly/daily transaction volumes (LCs, BGs, collections), concurrent back-office + corporate portal users, and whether AI/OCR document checking is in Phase-1 scope.",
                "Directly drives COTS license tiering, compute autoscaling sizing, and optional IDP/OCR partner licensing.",
            ),
            (
                r_iso[0],
                "High",
                "Exact SWIFT CBPR+ usage guideline release and target ISO 20022 MX versions for pacs.008, pacs.009, and camt.053 are not pinned.",
                "Which SWIFT CBPR+ / RBI RTGS ISO 20022 schema release version must be certified at go-live, and is an enterprise MT-MX translation hub already deployed or within bidder scope?",
                "Determines whether native COTS MX adapters suffice or a dedicated CBPR+ coexistence translation layer must be scoped in PI-1.",
            ),
            (
                r_reg[0],
                "Blocker",
                "Integration mechanism with RBI EDPMS/IDPMS and Customs ICEGATE (direct AD bank SFTP gateway vs existing regulatory middleware) is ambiguous.",
                "Does the Bank submit EDPMS/IDPMS XML returns directly to RBI's secured gateway or via an existing regulatory reporting hub, and what is the current count of unliquidated Shipping Bills / BOEs?",
                "Materially impacts custom statutory adapter effort (25-45 SP), historical exception remediation scope, and UAT statutory sign-off timeline.",
            ),
            (
                r_reg[-1],
                "Blocker",
                "Cloud landing zone maturity and FIPS 140-2/3 HSM custody model (AWS CloudHSM dedicated cluster vs AWS KMS CMK) in India regions are not specified.",
                "Does the Bank have an RBI-compliant AWS India landing zone (ap-south-1 / ap-south-2) with Direct Connect in place, and does Infosec mandate dedicated CloudHSM or KMS Customer Managed Keys?",
                "Dedicated CloudHSM clusters and new MPLS/Direct Connect provisioning add 6-8 weeks of lead time and recurring infrastructure cost.",
            ),
            (
                r_api_dr[0],
                "Medium",
                "Corporate ERP connectivity protocols (REST/JSON FAPI 2.0 only vs legacy host-to-host SFTP/pain.001 batch files) and peak API rate limits are unstated.",
                "Beyond FAPI 2.0 Open APIs, how many anchor corporate ERPs require host-to-host SFTP batch integration at launch, and is an existing API Gateway / IdP available for OAuth2 consent?",
                "Affects API Gateway licensing, corporate onboarding waves, and external penetration testing (VAPT) scope.",
            ),
            (
                r_mig_cbs[0],
                "Blocker",
                "Legacy data quality, archive format of 5-year closed contracts, and permitted weekend cutover blackout window are not defined.",
                "Are the 5 years of closed trade history required inside the active COTS transactional schema or an India-resident read-only audit store, and what maximum weekend cutover window (hours) is approved?",
                "Migrating 5 years of closed contracts into live COTS tables vs an archival audit store changes PI-3 migration effort by 30-40%.",
            ),
            (
                r_mig_cbs[-1],
                "High",
                "Legacy Core Banking System (CBS) and Treasury FX integration transport (synchronous REST/ISO 8583 vs MQ/SOAP) and latency SLAs are unspecified.",
                "Please share the interface protocol (REST, SOAP, ISO 8583, IBM MQ) and P95 response-time SLA of the legacy CBS for real-time limit earmarking, CASA accounting, and FX rate booking.",
                "Synchronous legacy mainframes/CBS without idempotent APIs require an anti-corruption queuing adapter (+1.3x integration multiplier).",
            ),
        ]

        questions: list[ClarificationQuestion] = []
        for idx, (req_item, prio, amb, prop_q, impact) in enumerate(q_specs, start=1):
            questions.append(
                ClarificationQuestion(
                    q_id=f"CQ-{idx:02d}",
                    req_id=req_item.req_id,
                    page_ref=req_item.page_ref,
                    category=req_item.category,
                    priority=prio,  # type: ignore[arg-type]
                    ambiguity_detected=amb,
                    proposed_question=prop_q,
                    impact_if_unanswered=impact,
                )
            )

        return BidQualificationOutput(
            go_no_go=gng,
            clarification_questions=questions,
        )

    def _fit_gap(self, prompt: MaskedText, ctx: dict[str, Any]) -> FitGapAssessment:
        req_dict = ctx.get("requirement") or {}
        chunks: list[dict[str, Any]] = ctx.get("chunks") or []
        req_only = f"{req_dict.get('category', '')} {req_dict.get('summary', '')}".strip().lower()
        text = req_only if req_only else str(prompt).lower()

        chunk_ids = [str(c["chunk_id"]) for c in chunks[:2] if c.get("chunk_id")]
        if not chunk_ids:
            return FitGapAssessment(
                score=FitScore.NEEDS_SME,
                confidence=0.25,
                vendor_notes={
                    v: "Needs SME verification — no grounded KB chunk matched." for v in VENDORS
                },
                reference_chunk_ids=[],
                rationale="No matching vendor reference chunk retrieved from banking-rag; flagged Needs SME.",
            )

        def _has_term(haystack: str, term: str) -> bool:
            if len(term) <= 4 and term.isalnum():
                return re.search(rf"\b{re.escape(term)}\b", haystack) is not None
            return term in haystack

        # Checklist #3: country-specific statutory reporting (EDPMS/IDPMS/XOS/FIU-IND)
        # and legacy migration / custom core connectors must NEVER be scored Out-of-Box.
        custom_keywords = (
            "edpms",
            "idpms",
            "xos",
            "fiu-ind",
            "str",
            "ctr",
            "statutory",
            "migration",
            "legacy",
            "cutover",
            "account aggregator",
            "custom",
            "bespoke",
        )
        config_keywords = (
            "localisation",
            "localization",
            "residency",
            "kyc",
            "aml",
            "ckycr",
            "sanctions",
            "pep",
            "iso 20022",
            "pacs.",
            "camt.",
            "pain.",
            "mt-to-mx",
            "mt to mx",
            "cbpr",
            "coexistence",
            "open banking",
            "oauth",
            "fapi",
            "api",
            "consent",
            "core banking",
            "cbs",
            "dr",
            "disaster recovery",
            "rpo",
            "rto",
            "encryption",
            "audit",
            "kms",
        )

        if any(_has_term(text, kw) for kw in custom_keywords):
            return FitGapAssessment(
                score=FitScore.CUSTOM_BUILD,
                confidence=0.84,
                vendor_notes={
                    "Finastra": "Indicative: requires custom India regulatory/legacy adapter around Trade Innovation hooks; verify with vendor.",
                    "Temenos": "Indicative: Transact provides integration framework; India statutory schema & legacy reconciliation require custom build; verify with vendor.",
                    "Finacle": "Indicative: partial India localization pack available, with bank-specific feed mapping & historical migration custom build; verify with vendor.",
                    "AWS": "Indicative: EventBridge, Step Functions, and Glue/Lambda pipelines host custom transformation & reconciliation workloads in India regions.",
                },
                reference_chunk_ids=chunk_ids,
                rationale=(
                    "Country-specific statutory reporting (EDPMS/IDPMS/FIU-IND) or legacy core/migration "
                    "scope requires custom adapter engineering, schema validation, and reconciliation."
                ),
            )

        if any(_has_term(text, kw) for kw in config_keywords):
            return FitGapAssessment(
                score=FitScore.CONFIG,
                confidence=0.88,
                vendor_notes={
                    "Finastra": "Indicative: configurable via Fusion/Trade Innovation message routing, screening connectors, and REST API policies; verify with vendor.",
                    "Temenos": "Indicative: configurable via Transact Integration/IRIS APIs, ISO 20022 mapping rules, and compliance hooks; verify with vendor.",
                    "Finacle": "Indicative: configurable via Finacle Connect, OAuth2/FAPI gateway policies, and audit/encryption parameters; verify with vendor.",
                    "AWS": "Indicative: configurable in AWS Mumbai (ap-south-1) and Hyderabad (ap-south-2) using KMS customer-managed keys, API Gateway, and Multi-AZ DR.",
                },
                reference_chunk_ids=chunk_ids,
                rationale=(
                    "Supported through standard platform configuration, parameterised ISO 20022 / Open Banking "
                    "policies, external KYC/AML connector wiring, and sovereign cloud deployment controls."
                ),
            )

        return FitGapAssessment(
            score=FitScore.OUT_OF_BOX,
            confidence=0.92,
            vendor_notes={
                "Finastra": "Indicative: standard Trade Innovation capability for LC, Guarantees, Collections, SCF, and SWIFT MT7xx; verify with vendor.",
                "Temenos": "Indicative: native Transact Trade Finance lifecycle module with SWIFT Category 7 workflows; verify with vendor.",
                "Finacle": "Indicative: native Finacle Trade Finance & Supply Chain Finance product lifecycle support; verify with vendor.",
                "AWS": "Indicative: managed resilient compute/database infrastructure supporting COTS trade engine deployment.",
            },
            reference_chunk_ids=chunk_ids,
            rationale=(
                "Core trade finance instrument lifecycle and SWIFT MT7xx processing are covered "
                "out-of-the-box by leading COTS trade platforms per KB matrix."
            ),
        )

    def _safe_plan(self, prompt: MaskedText, ctx: dict[str, Any]) -> SafePlan:
        raw_reqs = ctx.get("requirements") or []
        reqs = [RequirementItem.model_validate(r) for r in raw_reqs]
        revision = int(ctx.get("revision") or 0)

        if not reqs:
            reqs = [
                RequirementItem(
                    req_id="TF-001",
                    category="Trade Finance",
                    mandatory=True,
                    summary="Core trade finance platform baseline",
                    page_ref="1",
                )
            ]

        all_cits = [r.citation for r in reqs]

        def _pick_citations(keywords: tuple[str, ...], fallback_slice: slice) -> list[Citation]:
            matched = [
                r.citation
                for r in reqs
                if any(k in f"{r.category} {r.summary}".lower() for k in keywords)
            ]
            if matched:
                return matched
            sub = all_cits[fallback_slice]
            return sub if sub else [all_cits[0]]

        cits_trade = _pick_citations(
            ("lc", "letter of credit", "guarantee", "bg", "collection", "supply chain", "scf", "mt7"),
            slice(0, max(1, len(all_cits) // 3)),
        )
        cits_iso_api = _pick_citations(
            ("iso 20022", "pacs", "camt", "swift", "api", "open banking", "oauth", "fapi", "core"),
            slice(max(0, len(all_cits) // 3), max(1, (2 * len(all_cits)) // 3)),
        )
        cits_reg = _pick_citations(
            ("edpms", "idpms", "kyc", "aml", "sanctions", "ckycr", "fiu", "audit", "regulatory"),
            slice(max(0, (2 * len(all_cits)) // 3), len(all_cits)),
        )
        cits_mig_dr = _pick_citations(
            ("migration", "cutover", "dr", "rpo", "rto", "legacy", "uat", "availability"),
            slice(-max(1, len(all_cits) // 4), None),
        )
        cits_residency = _pick_citations(
            ("localisation", "localization", "residency", "india", "encrypt", "kms", "dr", "rbi"),
            slice(0, 2),
        )

        epics: list[Epic] = [
            Epic(
                epic_id="EPIC-01",
                title="Core Trade Finance Lifecycle & SWIFT MT7xx Foundation",
                pi=1,
                citations=cits_trade,
                stories=[
                    UserStory(
                        story_id="US-101",
                        title="Configure import/export LC, amendment, advising, and discrepancy workflows",
                        story_points=21,
                        citations=cits_trade[:2],
                    ),
                    UserStory(
                        story_id="US-102",
                        title="Enable Bank Guarantees, SBLC, Documentary Collections, and SCF onboarding",
                        story_points=21,
                        citations=cits_trade[-2:],
                    ),
                ],
            ),
            Epic(
                epic_id="EPIC-02",
                title="ISO 20022 Messaging, Open Banking APIs & Core Banking Integration",
                pi=1,
                citations=cits_iso_api,
                stories=[
                    UserStory(
                        story_id="US-201",
                        title="Implement ISO 20022 pacs.008/pacs.009/camt.053 translation & CBPR+ coexistence",
                        story_points=21,
                        citations=cits_iso_api[:2],
                    ),
                    UserStory(
                        story_id="US-202",
                        title="Expose FAPI 2.0 / OAuth2 corporate trade APIs and Core Banking accounting hooks",
                        story_points=21,
                        citations=cits_iso_api[-2:],
                    ),
                ],
            ),
            Epic(
                epic_id="EPIC-03",
                title="RBI Regulatory Reporting (EDPMS/IDPMS) & KYC/AML Screening Controls",
                pi=2,
                citations=cits_reg,
                stories=[
                    UserStory(
                        story_id="US-301",
                        title="Build custom RBI EDPMS/IDPMS & XOS statutory reporting extractors and recon",
                        story_points=34,
                        citations=cits_reg[:2],
                    ),
                    UserStory(
                        story_id="US-302",
                        title="Integrate real-time sanctions/PEP screening, CKYCR lookup, FIU-IND & immutable audit",
                        story_points=21,
                        citations=cits_reg[-2:],
                    ),
                ],
            ),
            Epic(
                epic_id="EPIC-04",
                title="Legacy Data Migration, Multi-Wave UAT, Cutover Rehearsals & Compliance Sign-Off",
                pi=3,
                citations=cits_mig_dr,
                stories=[
                    UserStory(
                        story_id="US-401",
                        title="Execute open LC/BG contract migration pipelines with dual-run balance reconciliation",
                        story_points=21,
                        citations=cits_mig_dr[:2],
                    ),
                    UserStory(
                        story_id="US-402",
                        title="Run 2 SIT/UAT business waves, 2 full weekend cutover dress rehearsals & DR failover test",
                        story_points=21,
                        citations=cits_mig_dr[-2:],
                    ),
                    UserStory(
                        story_id="US-403",
                        title="Complete regulatory compliance sign-off buffer, VAPT remediation, and go-live readiness",
                        story_points=13,
                        citations=cits_mig_dr[:1],
                    ),
                ],
            ),
        ]

        if revision >= 1:
            epics.insert(
                0,
                Epic(
                    epic_id="EPIC-05",
                    title="RBI Payment Data Localisation, Sovereign KMS Encryption & In-Country DR Boundary",
                    pi=1,
                    citations=cits_residency,
                    stories=[
                        UserStory(
                            story_id="US-501",
                            title="Pin primary (ap-south-1 Mumbai) & DR (ap-south-2 Hyderabad) with cross-border egress block",
                            story_points=13,
                            citations=cits_residency[:1],
                        ),
                        UserStory(
                            story_id="US-502",
                            title="Enforce India-resident HSM/KMS keys, TLS 1.3/AES-256 encryption & SAR localisation evidence",
                            story_points=13,
                            citations=cits_residency[-1:],
                        ),
                    ],
                ),
            )
            mermaid = "\n".join(
                [
                    "flowchart LR",
                    '  subgraph IN["AWS India Sovereign Boundary (ap-south-1 Mumbai / ap-south-2 Hyderabad)"]',
                    '    CH["Corporate Portal & Open Banking APIs (FAPI 2.0)"] --> GW["API Gateway & Consent / mTLS"]',
                    '    GW --> TF["COTS Trade Finance Core (LC / BG / Collections / SCF)"]',
                    '    TF --> ISO["ISO 20022 & SWIFT MT/MX Adapter (pacs.008 / camt.053)"]',
                    '    TF --> AML["KYC / AML / Sanctions & Immutable Audit (India KMS)"]',
                    '    TF --> REG["Custom RBI EDPMS / IDPMS & FIU-IND Reporting"]',
                    '    TF --> CBS["Core Banking, Treasury & GL Connector"]',
                    '    TF --> DR["In-Country Active-Passive DR & Reconciled Migration"]',
                    "  end",
                ]
            )
        else:
            mermaid = "\n".join(
                [
                    "flowchart LR",
                    '  CH["Corporate Portal & Open Banking APIs (FAPI 2.0)"] --> GW["API Gateway & OAuth2"]',
                    '  GW --> TF["COTS Trade Finance Core (LC / BG / Collections / SCF)"]',
                    '  TF --> ISO["ISO 20022 & SWIFT MT/MX Adapter (pacs.008 / camt.053)"]',
                    '  TF --> AML["KYC / AML / Sanctions & Audit Engine"]',
                    '  TF --> REG["Custom RBI EDPMS / IDPMS & FIU-IND Adapter"]',
                    '  TF --> CBS["Core Banking & Legacy Data Migration"]',
                ]
            )

        # Ensure every single parsed requirement is cited in at least one epic/story for 100% coverage.
        covered = {c.req_id for ep in epics for c in ep.citations}
        uncovered = [r.citation for r in reqs if r.req_id not in covered]
        if uncovered:
            last_ep = epics[-1]
            merged_cits = list(dict.fromkeys([*last_ep.citations, *uncovered]))
            updated_stories = list(last_ep.stories)
            if updated_stories:
                s0 = updated_stories[0]
                updated_stories[0] = s0.model_copy(
                    update={"citations": list(dict.fromkeys([*s0.citations, *uncovered]))}
                )
            epics[-1] = last_ep.model_copy(
                update={"citations": merged_cits, "stories": updated_stories}
            )

        total_sp = sum(ep.story_points for ep in epics)
        est_sprints = max(15, math.ceil(total_sp / 14))

        assumptions = [
            "Each SAFe Program Increment (PI) spans 5 two-week sprints (4 development sprints + 1 IP & compliance buffer sprint).",
            "Two full business UAT waves and two weekend cutover dress rehearsals are budgeted prior to production cutover.",
            "RBI EDPMS/IDPMS statutory feeds are delivered as custom localization adapters with parallel-run reconciliation.",
            "All payment and trade transaction data, backups, and KMS encryption keys remain strictly within India sovereign regions.",
            "Vendor capability mappings are indicative based on reference architecture and subject to vendor RFP confirmation.",
        ]

        return SafePlan(
            mermaid=mermaid,
            epics=epics,
            total_story_points=total_sp,
            estimated_sprints=est_sprints,
            assumptions=assumptions,
        )

    def _red_team(self, prompt: MaskedText, ctx: dict[str, Any]) -> RedTeamReport:
        raw_reqs = ctx.get("requirements") or []
        reqs = [RequirementItem.model_validate(r) for r in raw_reqs]
        revision_count = int(ctx.get("revision_count") or 0)

        if not reqs:
            reqs = [
                RequirementItem(
                    req_id="TF-001",
                    category="Regulatory",
                    mandatory=True,
                    summary="Baseline requirement",
                    page_ref="1",
                )
            ]

        def _find_cit(keywords: tuple[str, ...], fallback_idx: int = 0) -> Citation:
            for r in reqs:
                hay = f"{r.category} {r.summary}".lower()
                if any(k in hay for k in keywords):
                    return r.citation
            return reqs[min(fallback_idx, len(reqs) - 1)].citation

        cit_residency = _find_cit(
            ("localisation", "localization", "residency", "india", "rbi", "encrypt", "dr"), 0
        )
        cit_edpms = _find_cit(("edpms", "idpms", "xos", "regulatory", "fiu", "report"), 1)
        cit_iso = _find_cit(("iso 20022", "pacs", "camt", "swift", "mt", "cbpr"), 2)

        if revision_count == 0:
            risks = [
                RiskItem(
                    risk_id="RISK-01",
                    severity=Severity.CRITICAL,
                    category="Regulatory Compliance (RBI Data Localisation)",
                    description=(
                        "Initial SAFe architecture omits an explicit India sovereign deployment boundary "
                        "(ap-south-1 / ap-south-2), India-resident HSM/KMS key custody, and cross-border "
                        "telemetry/DR egress controls mandated by the RBI 2018 Payment Data Localisation circular."
                    ),
                    mitigation=(
                        "Add a dedicated PI-1 RBI Data Localisation & Sovereign KMS epic pinning primary, DR, "
                        "audit logs, and backups strictly within India regions with SAR audit attestation."
                    ),
                    citations=[cit_residency],
                ),
                RiskItem(
                    risk_id="RISK-02",
                    severity=Severity.HIGH,
                    category="Build-vs-Buy Realism (EDPMS / IDPMS)",
                    description=(
                        "COTS trade platforms require custom India localization adapters for RBI EDPMS/IDPMS "
                        "shipping-bill/BOE matching and AD-bank statutory return schemas."
                    ),
                    mitigation=(
                        "Retain Custom Build allocation in PI-2 with early RBI schema sandbox validation "
                        "and dual-run statutory reconciliation during UAT Wave 2."
                    ),
                    citations=[cit_edpms],
                ),
                RiskItem(
                    risk_id="RISK-03",
                    severity=Severity.MEDIUM,
                    category="Standards Coexistence (ISO 20022 & SWIFT MT7xx)",
                    description=(
                        "Coexistence between ISO 20022 MX settlement/cash messages (pacs.008, pacs.009, camt.053) "
                        "and SWIFT Category 7 MT7xx documentary trade messages risks structured field truncation."
                    ),
                    mitigation=(
                        "Adopt canonical ISO 20022 MX persistence with lossless MT-MX translation tables and "
                        "correspondent-bank CBPR+ regression test suites."
                    ),
                    citations=[cit_iso],
                ),
            ]
        else:
            risks = [
                RiskItem(
                    risk_id="RISK-01",
                    severity=Severity.LOW,
                    category="Regulatory Compliance (RBI Data Localisation — Mitigated)",
                    description=(
                        "Sovereign India cloud boundary, in-country DR, and KMS key residency are now incorporated "
                        "in EPIC-05; residual scope is external System Audit Report (SAR) sign-off before go-live."
                    ),
                    mitigation=(
                        "Schedule CERT-In empanelled auditor review during PI-3 compliance sign-off buffer sprint."
                    ),
                    citations=[cit_residency],
                ),
                RiskItem(
                    risk_id="RISK-02",
                    severity=Severity.MEDIUM,
                    category="Build-vs-Buy Realism (EDPMS / IDPMS)",
                    description=(
                        "Custom EDPMS/IDPMS statutory reporting adapter depends on clean historical shipping-bill "
                        "and BOE linkage from migrated legacy trade contracts."
                    ),
                    mitigation=(
                        "Run automated data-quality profiling in PI-2 and parallel statutory return reconciliation in UAT."
                    ),
                    citations=[cit_edpms],
                ),
                RiskItem(
                    risk_id="RISK-03",
                    severity=Severity.MEDIUM,
                    category="Standards Coexistence (ISO 20022 & SWIFT MT7xx)",
                    description=(
                        "Correspondent banks may apply varying CBPR+ usage guidelines on pacs.008/camt.053 fields "
                        "linked to trade settlement advisories."
                    ),
                    mitigation=(
                        "Execute automated SWIFT MyStandards / CBPR+ schema validation across top correspondent corridors."
                    ),
                    citations=[cit_iso],
                ),
            ]

        return RedTeamReport(risks=risks)


class LLMRouter:
    """Routes structured generation requests by tier while enforcing the `MaskedText` PII guardrail."""

    def __init__(
        self,
        backend: LLMBackend,
        *,
        mock: bool = False,
        fast_model: str | None = None,
        reasoning_model: str | None = None,
    ) -> None:
        self._backend = backend
        self.mock = mock
        self.tier_models: dict[ModelTier, str] = {
            "fast": fast_model or os.getenv("GEMINI_FAST_MODEL", "gemini-2.5-flash"),
            "reasoning": reasoning_model or os.getenv("GEMINI_REASONING_MODEL", "gemini-2.5-pro"),
        }

    def generate(
        self,
        tier: ModelTier,
        prompt: MaskedText,
        schema: type[T],
        *,
        task: str = "generic",
        context: dict[str, Any] | None = None,
    ) -> T:
        # Guardrail #3: unconditionally reject raw str or non-MaskedText objects.
        if not isinstance(prompt, MaskedText):
            raise TypeError(
                f"Guardrail #3 violation: LLMRouter.generate() requires `MaskedText` from `scrub()`, "
                f"got `{type(prompt).__name__}`."
            )
        if tier not in self.tier_models:
            raise ValueError(f"Unknown model tier '{tier}'. Expected 'fast' or 'reasoning'.")

        model_id = self.tier_models[tier]
        result = self._backend.complete(
            model=model_id,
            tier=tier,
            prompt=prompt,
            schema=schema,
            task=task,
            context=context,
        )
        if self.mock:
            est_prompt = max(1, len(str(prompt)) // 4)
            est_comp = max(1, len(result.model_dump_json()) // 4)
            _record_thread_usage(
                tier=tier,
                prompt_tokens=est_prompt,
                completion_tokens=est_comp,
                mock=True,
            )
        return result


def is_mock_llm_enabled() -> bool:
    return os.getenv("MOCK_LLM", "true").strip().lower() in {"1", "true", "yes", "on"}


def get_llm() -> LLMRouter:
    """Return an `LLMRouter` backed by `MockLLM` when `MOCK_LLM=true`, else `GeminiLLM`."""
    if is_mock_llm_enabled():
        return LLMRouter(MockLLM(), mock=True)
    return LLMRouter(GeminiLLM(), mock=False)
