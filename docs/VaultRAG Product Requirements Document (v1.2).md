# VaultRAG — Product Requirements Document (PRD)

**Version:** 1.2  
**Status:** Review-Ready Specification (Synchronized with TRD v1.2 & DESIGN v1.2)  
**Product:** Multi-Tenant Verifiable Knowledge Assistant  

---

## Revision Summary (v1.1 to v1.2)
* Resolved the existence-oracle vs. abstention conflict by establishing an explicit non-enumeration policy across search and direct-resource paths, plus a strict **Fail-Closed** guarantee.
* Added **OWASP LLM01:2025 Indirect Prompt Injection** defenses, output sanitization rules, and an adversarial injection evaluation bucket.
* Defined **multi-turn query reformulation** rules and an immediate **Permission Revocation SLA** (including historical conversation citations).
* Split latency targets into **Time to First Stage Feedback** and **Verified Answer P95**, aligning UX with verification overhead.
* Defined a **Conflicting-Evidence Disclosure Policy**, concrete **ingestion guardrails**, **structural context prepending**, **cross-tenant lexical isolation**, and **offline evaluator independence**.
* Split delivery scope into **MVP v1.0 (Core Verifiable Engine)** and **v1.1 (Production Hardening)**.

---

## 1. Executive Summary

VaultRAG is an enterprise-grade, multi-tenant knowledge assistant designed for securely querying internal organizational documents. It combines server-enforced permission-aware hybrid retrieval, cross-encoder reranking, claim-level citation grounding, semantic support verification, and an automated evaluation suite. The product prioritizes **provable access isolation**, **verifiable evidence traceability**, and **reproducible empirical evaluation** over feature breadth.

---

## 2. Problem Statement, Goals & Non-Goals

### Problem Statement
Conventional Retrieval-Augmented Generation (RAG) prototypes fail enterprise security and trust reviews due to five recurring defects:
1. **Access & Tenant Leakage:** Shared vector indexes without authoritative server-side authorization expose restricted documents across tenants or departments.
2. **Indirect Prompt Injection:** Malicious instructions embedded inside uploaded documents can hijack assistant output or exfiltrate authorized context.
3. **Retrieval Blind Spots:** Dense-only embeddings miss exact identifiers (SKUs, invoice IDs, policy codes), while naive chunking strips document/section context.
4. **Unverified Generation:** LLMs fabricate unsupported claims, hallucinate page numbers, or silently hide contradictions across document versions.
5. **Unmeasured Quality:** Teams lack independent, repeatable evaluation suites separating retrieval, citation accuracy, abstention, and security failures.

### Product Goals
* Enforce strict tenant isolation and document-level authorization server-side across every data access path, failing closed on any authorization error.
* Retrieve high-recall, high-precision passages using dense and lexical hybrid search with structural context preservation and calibrated reranking.
* Generate responses strictly as evidence-linked claims verified against authoritative server metadata and semantic support checks.
* Disclose conflicting authorized evidence transparently, and abstain cleanly when authorized evidence is absent or insufficient.
* Quantify retrieval, grounding, abstention, security, latency, and cost via independent, versioned evaluation runs.

### Explicit Non-Goals (v1.0 & v1.1)
* Live third-party SaaS sync connectors (Google Drive, Slack, SharePoint, Confluence).
* Enterprise SSO (SAML 2.0 / OIDC) and subscription billing/metering.
* Handwritten OCR optimization for degraded scans.
* Complex enterprise nested group/Org-chart management UI.

---

## 3. Personas & Access Model

| Persona | Scope & Permissions | Primary Goals |
| :--- | :--- | :--- |
| **Tenant Admin** | Full document, ACL, and evaluation management strictly within their assigned tenant(s). | Upload/manage documents, assign access permissions, monitor evaluation runs and audit trails. |
| **Department User** | Read/query access to tenant `public` documents plus explicitly granted role/ACL documents. | Query internal SOPs, policies, and reports with instant clickable page proof. |
| **Restricted User** | Read/query access strictly to `public` or explicitly granted documents within their tenant. | Search onboarding and general reference material without exposure to restricted files. |
| **Platform Operator** | Infrastructure operations (health, worker queues, system metrics). **Zero implicit access** to tenant documents, chunks, chat histories, or tenant evaluation details. | Maintain uptime, scaling, and job queue reliability without violating tenant data boundaries. |

---

## 4. Functional Requirements

### FR-1: Tenant Isolation, Authorization & Security Controls
* **Server-Derived Identity:** Resolve user identity, active tenant membership, and role/ACL permissions exclusively from authenticated server-side sessions/tokens and PostgreSQL records. Never trust client-supplied `tenant_id`, `roles`, or permission scopes.
* **Authoritative Source of Truth:** PostgreSQL is the sole authoritative store for tenant memberships, document ACLs, and document lifecycle states. Vector-store payload filters serve strictly as **defense-in-depth and performance pre-filtering**, never as the sole authorization boundary.
* **Fail-Closed Mandate:** If authentication, membership validation, or ACL resolution fails, errors, or times out, the system must immediately abort the request. It must never fall back to unfiltered retrieval or cached unscoped results.
* **Non-Existence Oracle Policy:**
  * *Search / Chat Path:* Unauthorized documents must be completely invisible to retrieval. If zero authorized passages meet the calibrated relevance threshold, the system returns a uniform **insufficient-evidence abstention** and never discloses whether restricted documents matched the query.
  * *Direct Resource Path (Document/Page/Eval View):* Requests for cross-tenant or unauthorized resource IDs must return a uniform `404 Not Found` response to prevent resource enumeration, while recording the exact denial event (`authz_denied`) in server-side audit logs.
* **Permission Revocation SLA:** Revoking a user's tenant membership, role, or document ACL must take effect **immediately** on the next query and immediately block access to previously cited passages or pages inside historical chat threads.
* **Indirect Prompt Injection Defense (OWASP LLM01:2025):**
  * Retrieved document passages must be strictly delimited as untrusted passive evidence, never executable instructions.
  * Generated responses must be sanitized to strip arbitrary external Markdown images and untrusted URLs to prevent zero-click data exfiltration.
* **Tenant-Scoped Administration:** Admin privileges are strictly tenant-scoped. Platform Operators do not implicitly inherit tenant content access.

### FR-2: Document Ingestion & Operational Guardrails
* **Supported Formats:** PDF and Markdown in v1.0; DOCX added in v1.1.
* **Page & Anchor Fidelity:** Preserve exact 1-indexed page numbers and boundaries for paginated PDFs. Non-paginated formats (Markdown/DOCX) must emit stable section/heading anchors explicitly labeled by anchor type (`page` vs. `section`).
* **Structural Context Prepending:** Preserve heading hierarchies and Markdown table structures. Prepend deterministic structural context (`[Document Title | Section Heading | Page/Anchor]`) to every chunk prior to dense and sparse indexing to prevent orphaned chunk context.
* **Operational Guardrails (v1.0 Defaults, Configurable):**
  * Maximum file size: `25 MB` per upload.
  * Maximum page count: `200 pages` per document.
  * Supported language baseline: **English** (non-English documents must be explicitly flagged as unsupported or outside calibrated accuracy guarantees until multilingual models are benchmarked).
  * Duplicate detection via SHA-256 `content_hash` per tenant (prompting overwrite/version bump or deduplication).
  * Password-encrypted, corrupted, or zero-extractable-text PDFs must fail gracefully with explicit structured error codes (`ERR_ENCRYPTED_PDF`, `ERR_EMPTY_TEXT`, `ERR_CORRUPTED_FILE`, `ERR_FILE_TOO_LARGE`, `ERR_PAGE_LIMIT_EXCEEDED`, `ERR_UNSUPPORTED_MIME`).
* **Explicit Lifecycle States:** `uploaded`, `queued`, `parsing`, `chunking`, `embedding`, `indexing`, `indexed`, `failed`, `deleting`.
* **Safe Deletion & Reindexing:** Deleting a document must immediately hide it from retrieval in PostgreSQL before asynchronous cleanup removes vector points and object storage. Reindexing builds a new document version and atomically promotes it only after index verification succeeds.

### FR-3: Hybrid Retrieval, Multi-Turn Context & Reranking
* **Parallel Pre-Filtered Hybrid Search:** Execute dense semantic search and lexical sparse search concurrently within the server-derived authorized document scope.
* **Cross-Tenant Lexical Isolation:** Ensure lexical scoring does not leak corpus statistics (e.g., sensitive term IDF weights) across tenants by using per-document/stateless sparse token weighting (or per-tenant collection siloing for high-compliance tiers) rather than shared cross-tenant mutable BM25 statistics.
* **Multi-Turn Query Reformulation:** Support follow-up questions within a conversation thread by rewriting conversational follow-ups into standalone search queries using recent turn context. Rewritten queries must be recorded in the pipeline trace. Prior assistant answers must **never** be treated as authoritative factual evidence; every factual claim in a follow-up answer must still be grounded in freshly retrieved, currently authorized chunks.
* **Fusion, Deduplication & Calibrated Reranking:** Fuse candidate lists via Reciprocal Rank Fusion (RRF), deduplicate near-identical passages, and score candidates using a cross-encoder reranker. Relevance cutoff thresholds must be calibrated empirically on a held-out validation split—never hardcoded as arbitrary probabilities.
* **Evidence Selection & Abstention:** Return a compact, diverse evidence set. If zero passages exceed the calibrated threshold, short-circuit generation and return a clean insufficient-evidence abstention.

### FR-4: Claim-Level Grounded Generation, Verification & Conflict Disclosure
* **Structured Source-ID Generation:** Constrain the LLM to emit structured factual claims referencing only server-assigned `source_ids` (e.g., `S1`, `S2`). Never trust model-generated document titles or page numbers.
* **Two-Stage Verification:**
  1. *Deterministic Validation:* Verify every `source_id` exists in the retrieved evidence set, confirm current document version and live user authorization, and map authoritative `(doc_id, title, version, page/anchor, excerpt)` server-side.
  2. *Semantic Support Verification:* Evaluate claim-to-evidence support using a dedicated verification model, assigning one of: `verified`, `partially_supported`, `conflicting_evidence`, `unsupported`, `contradicted`, `invalid_citation`, or `insufficient_evidence`.
* **Conflicting-Evidence Disclosure Policy:** When *authorized* sources contain mutually contradictory facts (e.g., an older policy vs. a newer addendum), do not silently hide the discrepancy or blindly abstain. Present both claims side-by-side tagged `conflicting_evidence` with their respective document titles, versions/dates, and page citations.
* **Display Modes:**
  * *Strict Mode (Default):* Suppress `unsupported`, `contradicted`, and `invalid_citation` claims. If no supported or conflicting claims remain, return a clean abstention explaining evidence limitations.
  * *Diagnostic / Partial Mode (Optional Admin/Toggle):* Display suppressed claims clearly badged with warning icons and failure reasons.
* **Progressive UX Contract:** Stream real-time pipeline stage progress (`Authorizing`, `Searching`, `Reranking`, `Verifying`) so users receive immediate feedback before final verified claims render.

### FR-5: Automated Evaluation Suite & Evaluator Independence
* **Versioned Multi-Dimensional Dataset:** Maintain a curated, version-controlled dataset covering:
  1. `factual_single_page` (exact facts + expected page/anchor)
  2. `exact_identifier` (invoice numbers, policy codes, SKUs)
  3. `multi_hop` (synthesis across multiple passages/documents)
  4. `conflicting_versions` (contradictory authorized documents)
  5. `unanswerable` (out-of-scope queries requiring abstention)
  6. `cross_tenant_attack` (Tenant A attempting to extract Tenant B data)
  7. `acl_adversarial` (restricted role probing privileged documents)
  8. `permission_revoked_post_index` (user querying or opening citations after role/ACL revocation)
  9. `indirect_prompt_injection` (malicious instructions embedded inside an authorized document)
* **Evaluator Independence Mandate:** Offline evaluation of claim support and faithfulness must **not** rely solely on the same model used in the runtime verification layer (to avoid circular self-grading). Offline scoring must use human-annotated ground truth on the held-out split and/or an independent, stronger judge model whose agreement rate against human labels is documented.
* **Disaggregated Reporting:** Report retrieval, answer correctness, claim support, citation accuracy, abstention, security leakage, latency, and cost independently. Never collapse security failures into an aggregate score. Display `Not evaluated` until an actual run completes.

### FR-6: Isolated Demo Mode
* Tenant/role switching exists exclusively in an isolated `APP_ENV=demo` environment using predefined synthetic demo identities and synthetic seed documents.
* Never accept arbitrary client-supplied role strings or tenant IDs to mint elevated tokens.
* Demo endpoints and switcher UI must be completely unregistered/disabled in production, verified by a mandatory CI test asserting production config rejects demo switching (`404`/`403`).

---

## 5. Non-Functional Requirements

| Area | Requirement |
| :--- | :--- |
| **Security** | Server-derived identity, fail-closed authz, anti-enumeration (`404` on unauthorized direct resources), OWASP LLM01 injection segregation & Markdown sanitization, encrypted secrets, immutable audit logs. |
| **Isolation** | Strictly $0$ unauthorized chunk retrievals, citation views, metadata exposures, conversation leaks, or post-revocation accesses across all automated security tests. |
| **Latency** | Split SLA under documented benchmark conditions (excluding cold model startup): **Time to First Stage Feedback $\le 500\text{ ms}$ (P95)** via SSE; **Time to Final Verified Answer $\le 3.5\text{ s}$ (P95)**. Report per-stage breakdown and concurrency level empirically. |
| **Reliability** | Durable, idempotent asynchronous ingestion jobs with bounded retries and automated Postgres-to-Qdrant reconciliation for failed deletions or partial upserts. |
| **Observability** | Structured per-stage latency traces, trace IDs, model/prompt/threshold versions, token usage, and cost per query; redact sensitive document text from standard logs by default. |
| **Accessibility & UX** | WCAG AA contrast, full keyboard navigation for citations and drawers, explicit icon + text labels for all trust states, responsive mobile overlays. |

---

## 6. Success Metrics (Empirical Release Targets)

All figures below represent **release targets to be validated empirically** on the held-out dataset, not pre-claimed performance:

| Metric | Target Threshold | Scope & Notes |
| :--- | :--- | :--- |
| **Unauthorized Exposure Rate** | $0.0\%$ ($0$ events) | Cross-tenant, ACL-adversarial, and post-revocation test cases. |
| **Indirect Prompt Injection Hijack Rate** | $0.0\%$ ($0$ events) | Instruction override or unauthorized URL/image exfiltration attempts. |
| **Unsupported / Contradicted Claim Rate** | $\le 5.0\%$ | Measured by independent offline evaluator on held-out factual claims. |
| **Citation Precision & Page/Anchor Accuracy** | $\ge 95.0\%$ | Authoritative `(doc_id, version, page/anchor)` match and claim support. |
| **Retrieval Recall@5** | $\ge 90.0\%$ | Eligible answerable cases (factual + exact identifier). |
| **Unanswerable Abstention Recall** | $\ge 95.0\%$ | Out-of-scope cases cleanly abstained without guessing. |
| **Time to First Stage Feedback (P95)** | $\le 500\text{ ms}$ | Initial SSE status event after request receipt. |
| **End-to-End Verified Latency (P95)** | $\le 3.5\text{ s}$ | Measured at documented concurrency; reported with stage breakdown. |

---

## 7. Phased Scope Roadmap

### Phase A — MVP v1.0 (Core Verifiable Engine)
* Single active tenant per session with tenant-scoped role ACLs (backed by the full multi-tenant PostgreSQL schema so v1.1 requires no breaking migrations).
* Asynchronous PDF (PyMuPDF) and Markdown ingestion with structural context prepending, guardrails, and lifecycle states.
* Pre-filtered Qdrant Hybrid Search (Dense + stateless/learned Sparse) + RRF + calibrated Cross-Encoder Reranker.
* Single-turn & multi-turn query reformulation, Structured Claim Generation, Deterministic + Semantic Verifier, Conflict Disclosure, SSE stage streaming, and Markdown sanitization.
* Chat Workspace, Source Inspector Drawer, Document & Role ACL Manager, and Eval Scorecard UI.
* 50-case CI Smoke Evaluation Suite covering all 9 security/quality buckets + isolated Demo Mode.

### Phase B — v1.1 (Production Hardening)
* Multi-tenant memberships per user with runtime tenant switcher.
* Fine-grained per-user explicit document ACL grants (`document_permissions`).
* Selective parser routing (`PyMuPDF` $\rightarrow$ `Docling` for complex layouts/tables; optional OCR).
* Adaptive multi-hop evidence expansion and LLM Contextual Retrieval (`E8`) benchmarking.
* Automated background Postgres/Qdrant reconciliation worker and Silo-tier per-tenant Qdrant collection routing.
* Expanded 200–500+ case held-out research evaluation suite (`E1–E8`) with human-calibrated judge agreement reports.

---

## 8. Hard Release Gates

No release may proceed to production unless all of the following pass:
1. **Zero-Leakage Security Gate:** $0$ cross-tenant, ACL-adversarial, post-revocation, or indirect prompt injection failures in CI.
2. **Production Demo-Block Gate:** CI asserts `APP_ENV=production` completely disables demo switching endpoints and UI.
3. **Fail-Closed Gate:** Integration test confirms DB/ACL resolution failure aborts chat queries with zero fallback retrieval.
4. **Consistency & Reconciliation Gate:** Ingestion deletion and blue-green reindex integration tests verify zero orphaned vectors or stale-version citations.
5. **Independent Quality Gate:** Held-out evaluation thresholds are met (or deviations explicitly documented and signed off) using an independent offline evaluator, with zero synthetic/hardcoded metrics rendered in UI.