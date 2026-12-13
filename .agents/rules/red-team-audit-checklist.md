---
trigger: manual
description: "Manual BFSI compliance and pre-sales audit checklist. Mention with @red-team-audit-checklist before final review."
---
# BFSI Red-Team Audit Checklist

Verify the generated proposal and codebase against all five checks before sign-off:
1. **Regulatory Coverage:** Flag missing controls for RBI data localization, KYC/AML screening, audit trails, and encryption at rest/in transit.
2. **Standards Accuracy:** Confirm ISO 20022 message references (e.g., `pacs.008`, `camt.053`), SWIFT MT-to-MX mappings, and Open Banking API specs match the RFP scope.
3. **Build-vs-Buy Realism:** Challenge any `Out-of-Box` score that ignores country-specific regulatory reporting (e.g., EDPMS/XOS) or legacy core integration effort.
4. **SAFe Delivery Sanity:** Check that PI estimates account for UAT waves, data migration, cutover dress rehearsals, and compliance sign-off buffers.
5. **Export Integrity:** Confirm every exported `.xlsx` row and `.docx` section matches the human-approved Fit-Gap state with zero placeholder tokens.
