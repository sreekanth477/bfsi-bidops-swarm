---
domain: payments_standards
title: ISO 20022 MX and SWIFT Messaging Standards Reference
---

> Indicative public-level information; verify with vendor/regulator.

## Customer and Financial Institution Credit Transfers (pacs.008, pacs.009, pacs.002, pacs.004)

ISO 20022 Payments Clearing and Settlement (`pacs`) messages govern interbank settlement legs associated with cross-border payments and trade finance settlements. `pacs.008` (`FIToFICustomerCreditTransfer`) carries customer credit transfers with structured debtor/creditor names, hybrid/structured postal addresses, BIC/LEI identifiers, purpose codes, and mandatory Unique End-to-End Transaction Reference (UETR). `pacs.009` (`FinancialInstitutionCreditTransfer`) handles bank-to-bank cover payments and nostro funding transfers, including `pacs.009` COV carrying underlying `pacs.008` customer details for sanctions transparency. `pacs.002` (`FIToFIPaymentStatusReport`) communicates positive/negative clearing status and standardized ISO rejection reason codes, while `pacs.004` (`PaymentReturn`) executes post-settlement return of funds with original transaction lineage.

## Cash Management and Account Reporting (camt.052, camt.053, camt.054, camt.056)

ISO 20022 Cash Management (`camt`) messages replace legacy SWIFT Category 9 statements for nostro/vostro reconciliation, trade proceeds tracking, and corporate treasury reporting. `camt.052` (`BankToCustomerAccountReport`) provides intraday account balance and transaction snapshots. `camt.053` (`BankToCustomerStatement`) delivers authoritative end-of-day booked account statements used by trade platforms and core banking reconciliation engines to confirm foreign correspondent settlement. `camt.054` (`BankToCustomerDebitCreditNotification`) delivers event-driven real-time credit and debit advices—critical for triggering automated export bill realization and IRM generation in India EDPMS workflows. `camt.056` (`FIToFIPaymentCancellationRequest`) standardizes interbank recall and cancellation requests prior to or after settlement.

## Corporate Payment Initiation and Status (pain.001, pain.002)

ISO 20022 Payments Initiation (`pain`) schemas standardize corporate-to-bank host-to-host and API-based treasury connectivity. `pain.001` (`CustomerCreditTransferInitiation`) enables corporate ERP systems to initiate domestic or cross-border supplier settlements, advance import remittances, and open-account trade payments with rich structured remittance blocks (`RmtInf`) referencing multiple commercial invoice numbers, credit notes, and tax deductions. `pain.002` (`CustomerPaymentStatusReport`) returns syntactic validation, technical acknowledgement (`ACTC`), sanctions/limit review status (`PDNG`), acceptance for settlement (`ACSP`/`ACSC`), or itemized rejection diagnostics (`RJCT`) back to the originating corporate ERP or trade portal.

## SWIFT MT to ISO 20022 MX Mapping Reference

During modernization and SWIFT CBPR+ migration, trade finance and payment hubs must maintain deterministic translation and rich-data persistence across legacy FIN MT and ISO 20022 MX formats:

| Legacy SWIFT MT | Target ISO 20022 MX | Business Function | Key Mapping & Data Truncation Risks |
| --- | --- | --- | --- |
| `MT103` / `MT103+` | `pacs.008` | Single Customer Credit Transfer | MX supports structured addresses, LEI, Ultimate Debtor/Creditor, and 140+ char remittance; down-converting MX to MT risks `+` truncation indicators. |
| `MT202` / `MT202COV` | `pacs.009` (Core / COV) | Financial Institution Transfer / Cover | Cover payments must preserve underlying customer parties in `UndrlygCstmrCdtTrf` for AML/sanctions screening. |
| `MT940` / `MT950` | `camt.053` | End-of-Day Account Statement | MX captures full UETR, end-to-end IDs, and structured bank transaction codes (`BkTxCd`) lost in MT940 `:61:`/`:86:` fields. |
| `MT942` | `camt.052` | Intraday Account Report | Enables near-real-time nostro liquidity monitoring and intraday trade bill matching. |
| `MT900` / `MT910` | `camt.054` | Confirmation of Debit / Credit | Triggers automated export/import bill settlement notifications and correspondent fee reconciliation. |
| `MT192` / `MT292` | `camt.056` | Request for Cancellation | Structured cancellation reason codes and case assignment tracking. |

## CBPR+ Coexistence and Trade Finance MT7xx Category 7 Scope

A critical architectural distinction in banking RFPs is separating cross-border payments migration from documentary trade messaging. Under SWIFT Cross-Border Payments and Reporting Plus (CBPR+), cross-border payment and cash reporting messages (Categories 1, 2, and 9) have migrated to ISO 20022 MX (`pacs` and `camt`). However, documentary trade finance instruments—Letters of Credit (`MT700`, `MT707`, `MT710`, `MT720`, `MT750`), Bank Guarantees/SBLC (`MT760`, `MT767`), free-format `MT799`, and Documentary Collections (`MT400`, `MT410`, `MT412` in Category 4)—continue operating on SWIFT FIN MT Category 7 and Category 4 standards globally, alongside niche `tsmt` (Trade Services Management) XML schemas for open-account workflows. Consequently, a compliant trade finance platform MUST support dual-stack messaging: native SWIFT MT7xx/MT4xx for documentary instruments AND ISO 20022 MX (`pacs.008`, `pacs.009`, `camt.052`/`053`/`054`) for payment settlement and nostro reconciliation.

## RBI and NPCI Domestic ISO 20022 Adoption Context

Within India, the Reserve Bank of India (RBI) NextGen RTGS system natively operates on ISO 20022 XML messaging (`pacs.008` for customer transfers, `pacs.009` for interbank transfers, `pacs.002` acknowledgements, and `camt` liquidity/statement notifications). Indian Authorised Dealer (AD) banks modernizing trade finance must reconcile cross-border SWIFT CBPR+ MX messages with domestic INR settlement legs routed over RBI RTGS/NEFT and NPCI payment rails. Storing native ISO 20022 XML payloads without lossy 35x4 character MT truncation preserves full exporter/importer legal names, GSTIN/IEC references, and structured purpose codes needed for FEMA and EDPMS/IDPMS compliance audits.
