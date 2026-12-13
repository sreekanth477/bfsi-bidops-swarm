---
domain: open_banking
title: Open Banking, Account Aggregator, and Corporate Trade API Patterns
---

> Indicative public-level information; verify with vendor/regulator.

## India Account Aggregator (ReBIT Technical Specifications)

India's consent-driven Open Banking ecosystem operates under the Reserve Bank of India NBFC-Account Aggregator (AA) framework standardized by Reserve Bank Information Technology Pvt Ltd (ReBIT) API specifications. Banks participate as Financial Information Providers (FIPs) exposing standardized encrypted financial data schemas, and as Financial Information Users (FIUs) consuming GST returns, cash-flow statements, and multi-bank CASA turnovers for automated Supply Chain Finance (SCF) and working-capital credit underwriting. Technical mandates include detached JWS request signing, end-to-end Curve25519 ECDHE + AES-GCM payload encryption (so the intermediary AA remains data-blind), central Sahamati registry certificate discovery, and machine-readable electronic consent artefacts aligned with Data Empowerment and Protection Architecture (DEPA) principles.

## UK OBIE and Berlin Group NextGenPSD2 Reference Patterns

When exposing corporate Trade Finance and Transaction Banking Open APIs (LC/BG initiation, documentary collection tracking, guarantee verification, and trade working-capital status), enterprise architectures frequently adopt design patterns from UK Open Banking Implementation Entity (OBIE) and Berlin Group NextGenPSD2 XS2A standards. Key patterns include resource-oriented RESTful URI versioning (`/v1/trade/letters-of-credit`), mandatory `Idempotency-Key` (`x-idempotency-key`) enforcement on state-changing `POST` requests to prevent duplicate LC/BG issuance on network retries, correlation headers (`X-Request-ID`), detached JWS payload non-repudiation signatures (`x-jws-signature`) for corporate instruction integrity, and ISO 20022-aligned JSON field semantics.

## OAuth 2.0, OpenID Connect, and FAPI Security Profile

External corporate ERP and fintech partner APIs in BFSI environments must implement Financial-grade API (FAPI 1.0 Advanced or FAPI 2.0 Security Profile) over OAuth 2.0 and OpenID Connect rather than static API keys or basic authentication. Mandatory controls include Pushed Authorization Requests (PAR, RFC 9126), Private Key JWT (`private_key_jwt`) client authentication, and sender-constrained access tokens using OAuth 2.0 Mutual-TLS Client Certificate-Bound Access Tokens (RFC 8705) or DPoP so stolen bearer tokens cannot be replayed from unauthorized hosts. Access tokens remain short-lived (5–15 minutes) and enforce least-privilege scopes such as `trade:lc:initiate`, `trade:bg:read`, `trade:documents:upload`, and `trade:webhooks:manage`.

## Granular Consent Management and Corporate Entitlements

Corporate banking Open APIs require multi-dimensional consent and entitlement enforcement beyond retail single-user OAuth flows. The consent management layer binds a corporate client's technical service certificate to specific Customer Information File (CIF) numbers, subsidiary legal entities, permitted trade instruments, currency/amount authorization thresholds, and multi-signatory corporate approval workflows (e.g., ERP submits a draft LC via API into a `Pending Corporate Checker Approval` state, or supplies dual cryptographic detached signatures). Every consent grant, scope modification, delegation, expiry, and instant revocation is persisted in an immutable consent ledger accessible to both corporate administrators and bank compliance auditors.

## API Gateway, mTLS, Rate Limiting, and Throttling

An enterprise API Gateway tier sits in an India-hosted DMZ ahead of the trade finance application, enforcing transport, traffic, and payload protections. Key controls include mutual TLS (mTLS 1.3) termination with automated OCSP/CRL revocation checking against trusted CA/partner certificates, strict OpenAPI 3.1 JSON Schema and max-payload-size validation (including virus/malware scanning on multipart PDF trade document uploads), OWASP API Top-10 protections (BOLA/IDOR CIF ownership checks), and tiered token-bucket rate limiting and burst quotas per corporate tenant. Circuit breakers and bulkhead queues shield downstream COTS trade engines and legacy Core Banking Systems from partner retry storms, while gateway log filters scrub PII, PAN, and account numbers prior to observability ingestion.

## Asynchronous Webhooks, Event Patterns, and Partner Sandbox

Because documentary trade workflows span hours or days (credit check, sanctions review, maker-checker approval, SWIFT `MT700`/`MT760` transmission, correspondent acknowledgement, discrepancy notice), Open API platforms pair synchronous `202 Accepted` submission endpoints with outbound event-driven webhooks. Webhook deliveries use mTLS or HMAC-SHA256 / JWS signatures (`X-Webhook-Signature`, `X-Webhook-Timestamp`) for authenticity and replay defense, unique `event_id` keys for consumer idempotency, exponential backoff retries across transient corporate endpoint outages, and a pull-based `/events` replay endpoint for missed notifications. Banks also provision an isolated Developer Portal and Partner Sandbox seeded with synthetic trade fixtures (`Bharat Mercantile` style dummy CIFs, never production data) for corporate ERP certification.
