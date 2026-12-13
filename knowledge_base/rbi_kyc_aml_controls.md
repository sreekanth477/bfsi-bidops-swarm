---
domain: regulatory
title: RBI KYC, AML, Data Localization, and Cyber Controls Reference
---

> Indicative public-level information; verify with vendor/regulator.

## RBI Master Direction on Know Your Customer (KYC), CKYCR, and V-CIP

Regulated Indian banks must enforce the RBI Master Direction – Know Your Customer (KYC) Direction across all corporate and retail trade finance counterparties. Controls include Customer Identification Procedure (CIP), risk-categorized Customer Due Diligence (CDD), Enhanced Due Diligence (EDD) for high-risk jurisdictions or non-face-to-face trade relationships, and Ultimate Beneficial Owner (UBO) verification for corporate applicants and Supply Chain Finance anchors/spokes. Trade onboarding platforms must integrate with the Central KYC Records Registry (CKYCR) operated by CERSAI to fetch/update 14-digit CKYC identifiers, validate PAN/GSTIN/IEC credentials, and—where digital signatory onboarding uses Video-based Customer Identification Process (V-CIP)—enforce live geo-tagging within India, liveness detection, concurrent auditor sign-off, and encrypted audio-video archival.

## Sanctions, PEP Screening, and Trade-Based Money Laundering (TBML)

Under RBI AML guidelines and FEMA trade regulations, banks must execute real-time pre-transaction and lifecycle screening across every trade instrument (LCs, BGs, Collections, and SCF invoices). Screening scope spans all named and narrative entities: applicant, beneficiary, advising/confirming/reimbursing banks, shipping lines, vessel names and IMO numbers, port of loading/discharge, transshipment hubs, Politically Exposed Persons (PEPs), and dual-use/SCOMET goods descriptions against UN Security Council, OFAC, EU, UK HMT, and Indian MHA lists. In addition, Trade-Based Money Laundering (TBML) controls flag over/under-invoicing against commodity price benchmarks, phantom shipping routes, dark-vessel AIS gaps, third-party settlements from unrelated jurisdictions, and repeated last-minute beneficiary amendments.

## FIU-IND Statutory Reporting (STR, CTR, CCR, CBWTR)

Under the Prevention of Money Laundering Act (PMLA) and PML (Maintenance of Records) Rules, Indian banks must feed transaction and alert telemetry from trade finance systems into the enterprise AML engine for statutory submission to Financial Intelligence Unit – India (FIU-IND) via FINnet 2.0 schemas. Mandatory filings include Suspicious Transaction Reports (STR) within 7 days of confirming suspicion (including attempted or rejected trade transactions with zero monetary threshold), Cash Transaction Reports (CTR), Counterfeit Currency Reports (CCR), and Cross-Border Wire Transfer Reports (CBWTR) capturing every cross-border remittance exceeding INR 5 lakh (or foreign currency equivalent) originating in or destined for India with full originator and beneficiary details.

## RBI Payment and Banking Data Localization Mandate (2018 Circular)

Pursuant to the RBI Circular on Storage of Payment System Data (DPSS.CO.OD.No.2785/06.08.005/2017-18, April 2018) and RBI Digital Lending / IT Outsourcing storage directives, regulated entities must ensure that entire end-to-end payment and banking transaction data—comprising customer PII, LC/BG instrument terms, SWIFT/ISO 20022 messages, clearing/settlement details, backups, disaster recovery replicas, and operational/security logs—is stored exclusively on systems physically located in India. For cross-border trade transactions involving an overseas correspondent bank leg, a copy of the foreign processing data may pass abroad strictly for transaction execution, provided foreign copies processed by outsourced processors are purged abroad within 1 business day / 24 hours and the complete authoritative record resides in India for regulatory inspection.

## Immutable Audit Trails, Maker-Checker, and Log Retention

RBI IT Governance, PMLA record-maintenance rules, and IS Audit norms mandate strict four-eyes maker-checker segregation across all financial, limit-override, discrepancy-waiver, sanctions-release, and system-configuration actions. Trade platforms must produce immutable, tamper-evident audit logs (backed by cryptographic hash chaining or WORM storage such as Amazon S3 Object Lock in compliance mode) capturing actor identity, source IP, timestamp (synchronized to Indian NTP servers), before/after field diffs, and SWIFT/MX payload digests. Transaction records, KYC evidence, and compliance audit trails must be retained in retrievable form within India for a minimum of 5 to 10 years following transaction completion or cessation of the customer business relationship.

## Encryption at Rest, Encryption in Transit, and Key Management

Banking security baselines require defense-in-depth cryptographic controls across all trade finance tiers. Data at rest—spanning relational databases, document imaging buckets, search indexes, message broker persistence, and DR backups—must use AES-256 encryption backed by FIPS 140-2 Level 3 or FIPS 140-3 validated Hardware Security Modules (HSM) or cloud KMS using bank-owned Customer Managed Keys (CMK) with automated annual rotation and split-knowledge key ceremony governance. Data in transit must enforce TLS 1.3 (or minimum TLS 1.2 with forward-secret AEAD cipher suites) externally and mutual TLS (mTLS) internally across microservices, Core Banking adapters, and SWIFT Alliance gateways, alongside field-level tokenization or masking before non-production or external LLM usage.

## CERT-In 6-Hour Incident Reporting and RBI IT Outsourcing / Cloud Guidelines

Under CERT-In Cyber Security Directions (April 2022), all Indian banks and cloud service deployments must synchronize system clocks with NIC/NPL Network Time Protocol (NTP) servers, maintain rolling ICT and security logs within India for at least 180 days, and report specified cyber security incidents (data breaches, unauthorized API access, DDoS, ransomware, supply-chain compromise) to CERT-In within 6 hours of detection—requiring automated SIEM/SOAR alerting hooks. Furthermore, the RBI Master Direction on Outsourcing of Information Technology Services (2023) mandates cloud tenant isolation, contractual right-to-audit for the bank and RBI inspectors, tested cloud exit/portability plans, subcontractor concentration risk tracking, and continuous SOC 2 Type II / ISO 27001 compliance attestation.
