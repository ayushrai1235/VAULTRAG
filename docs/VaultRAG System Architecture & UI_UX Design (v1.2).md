# VaultRAG — System Architecture & UI/UX Design

**Version:** 1.2  
**Status:** Review-Ready Architecture & UI Specification (Synchronized with PRD v1.2 & TRD v1.2)  

---

## 1. High-Level System Architecture

```mermaid
flowchart TD
    UI[Next.js Workspace<br/>SSE Client + Strict Sanitizer] -->|HTTPS + JWT| API[FastAPI Gateway]
    API --> AUTH[Fail-Closed Auth + Membership<br/>& ACL Resolver]
    AUTH <--> PG[(PostgreSQL 16<br/>Authoritative DB + RLS)]
    AUTH -->|Fail / Timeout| ABORT[Abort 401/403/503<br/>Zero Fallback]

    API --> ORCH[Query Orchestrator<br/>SSE Stage Streamer]
    ORCH --> REW[Multi-Turn Query Rewriter]
    REW --> EMB[Query Dense + Sparse Encoder]
    EMB --> QD[(Qdrant Hybrid Index<br/>Pre-Filtered Defense-in-Depth)]
    QD -->|Top-20 RRF Candidates| RECHECK[Live PostgreSQL ACL<br/>& Active-Version Recheck]
    RECHECK <--> PG
    RECHECK --> RERANK[Cross-Encoder Reranker<br/>+ Calibrated Threshold Gate]
    RERANK -->|0 Pass| ABST[Uniform Insufficient-Evidence<br/>Abstention]
    RERANK -->|Top 3-6 Diverse Chunks| LLM[Structured LLM<br/>XML Evidence Delimiters]
    LLM --> DET[Stage A: Deterministic ID/Version<br/>Map + Output Sanitizer]
    DET --> VER[Stage B: Semantic Support Verifier<br/>LettuceDetect / HHEM / NLI]
    VER --> FINAL[Verified Claims + Conflicts<br/>+ Audit Log]
    FINAL --> PG
    FINAL -->|SSE Final Event| UI

    API --> Q[(Redis Job Queue)]
    Q --> WRK[Async Worker<br/>Parser / Contextual Chunker / Embedder]
    WRK --> QD
    WRK --> PG
    REC[Reconciliation Sweeper] <--> PG
    REC <--> QD
    API --> EVAL[Independent Eval Runner]
    EVAL --> PG
```

### Trust Boundaries
1. **Browser / Next.js Client is Untrusted:** Client-supplied tenant IDs, roles, or document scopes are ignored. All Markdown rendering runs through a strict allowlist sanitizer blocking external image embeds and arbitrary HTML.
2. **PostgreSQL is Authoritative:** Memberships, ACLs, active document versions, and deletion states are always verified against PostgreSQL before generation and before returning any page/citation.
3. **Qdrant is Defense-in-Depth:** Payload filters minimize exposure and accelerate search, but every retrieved chunk undergoes a live PostgreSQL active-version and ACL recheck before entering the LLM context.
4. **Retrieved Document Text is Untrusted Data:** All indexed document passages are treated as potential indirect prompt-injection vectors (OWASP LLM01:2025) and strictly segregated from system instructions.
5. **Demo Isolation Boundary:** Demo identity switching exists strictly in `APP_ENV=demo` with fixed synthetic personas and is physically unregistered in production.

---

## 2. Core End-to-End Flows

### 2.1 Query, Progressive SSE Feedback & Verification Flow
1. **Request & Fail-Closed Auth:** User submits query (`POST /api/v1/chat/query`). API validates JWT and resolves active membership/ACLs from PostgreSQL. Any failure immediately aborts (`401`/`503`). Immediately emits `event: stage` (`authorizing`).
2. **Multi-Turn Query Reformulation:** If the thread has prior turns, rewrites conversational references into a standalone query (logged in trace; prior assistant claims are never used as factual evidence).
3. **Pre-Filtered Hybrid Search:** Emits `event: stage` (`retrieving`). Computes dense + stateless/learned sparse vectors and queries Qdrant concurrently under `(tenant_id, acl_tokens)` filters, fusing Top-30 dense + Top-30 sparse via RRF ($k = 60$) into Top-20 candidates.
4. **Live Authoritative Recheck:** Verifies all Top-20 candidates against PostgreSQL (`status == 'indexed'`, `deleted_at IS NULL`, `document_version == active_version`, caller currently permitted). Silently discards any stale or revoked chunks.
5. **Rerank & Calibrated Gate:** Emits `event: stage` (`reranking`). Deduplicates near-identical chunks, scores candidates with cross-encoder, and filters by validation-calibrated threshold $\tau_{\text{cal}}$.
   * *If zero authorized chunks pass:* Short-circuits LLM generation and returns a **uniform insufficient-evidence abstention** (never revealing whether unauthorized documents matched).
6. **Structured Generation & Dual Verification:** Emits `event: stage` (`verifying`).
   * Passes Top 3–6 diverse chunks inside `<evidence id="S#">` XML tags to the structured-output LLM.
   * **Stage A (Deterministic):** Validates `source_ids`, maps authoritative `(doc_id, title, version, page/anchor, raw_text)` from PostgreSQL, and strips untrusted URLs/Markdown images.
   * **Stage B (Semantic Support):** Runs single-pass span verifier (LettuceDetect / HHEM-2.1-Open) or batched NLI. Assigns statuses (`verified`, `partially_supported`, `conflicting_evidence`, `unsupported`, `contradicted`, `invalid_citation`).
   * In Strict Mode, removes unsupported/contradicted claims; if none remain, converts to clean abstention.
7. **Audit & Final Event:** Writes non-PII trace and accessed `doc_ids` to `audit_logs`, saves structured message to `messages`, and emits `event: final`.

### 2.2 Permission Revocation & Historical Citation Flow
1. Admin removes a user's `finance` role or revokes a document ACL via `PATCH /api/v1/documents/{doc_id}/permissions` (updated immediately in PostgreSQL; Qdrant sync queued).
2. **Immediate Query Effect:** Next query runs Step 4 (Live Authoritative Recheck), immediately excluding chunks from the revoked document even before async Qdrant sync completes.
3. **Immediate Historical Citation Effect:** If the user reopens an older conversation and clicks a previously rendered citation pill (`[Q3_Audit.pdf • p.14]`), `GET /api/v1/documents/{doc_id}/page/14` rechecks live PostgreSQL ACLs, logs `authz_denied`, and returns `404 Not Found`. The Source Inspector gracefully displays: *"Source unavailable — this document is no longer accessible or has been removed."*

### 2.3 Asynchronous Ingestion, Versioning & Deletion Flow

```mermaid
flowchart TD
    U[Upload + Idempotency Key] --> VAL[Sync Guardrails:<br/>MIME, <=25MB, Authz]
    VAL -->|Invalid| ERR400[400/413 Structured Error Code]
    VAL -->|Valid| DB1[Create Document + Job<br/>status=queued]
    DB1 --> Q[Redis Queue]
    Q --> PARSE[Worker: Parse & Validate<br/>Encrypted / <=200 Pages / Empty Check]
    PARSE -->|Guardrail Fail| FAIL[Mark Failed + Error Code]
    PARSE --> CHUNK[Page/Section Chunker<br/>+ Structural Context Prepending]
    CHUNK --> EMB[Batch Dense + Sparse Embeddings]
    EMB --> UPS[Idempotent Qdrant Upsert<br/>Tagged target_version]
    UPS --> VER[Verify Qdrant Point Count]
    VER -->|Pass| PROMOTE[Atomic PG Update:<br/>active_version=target_version<br/>status=indexed]
    PROMOTE --> CLEAN[Async Purge Older Version Vectors]
    VER -->|Fail| RETRY[Bounded Retry / Mark Failed]
```

---

## 3. Security & Error-Handling UX Contract (Anti-Enumeration Matrix)

| Scenario | HTTP Status / Event | User-Facing Message | Server `audit_logs` Entry |
| :--- | :--- | :--- | :--- |
| **No authorized chunks meet threshold (even if restricted docs exist)** | `200` (`abstained: true`) | *"No authorized sources contained sufficient evidence to answer this question."* | `action: query`, `outcome: allow`, `retrieved_count: 0` |
| **Direct page/document view on cross-tenant or revoked doc ID** | `404 Not Found` | *"Source unavailable — this document is no longer accessible or has been removed."* | `action: authz_denied`, `outcome: deny`, `resource_id` |
| **Database / ACL resolver timeout or failure** | `503 Service Unavailable` | *"Unable to verify access permissions right now. Please try again."* | `action: query`, `outcome: error`, `code: AUTHZ_UNAVAILABLE` |
| **Encrypted or zero-text PDF upload** | Job `failed` | Explicit actionable message mapped from `ERR_ENCRYPTED_PDF` / `ERR_EMPTY_TEXT` | `action: upload`, `outcome: error`, `code` |
| **Demo-switch called in production** | `404 Not Found` | Standard 404 (endpoint unregistered) | Logged at ingress |

---

## 4. Visual Design Principles & Design Tokens

### Design Principles
* **High-Contrast Minimalism:** Clean, typography-led workspace inspired by Linear and Perplexity Pro—zero decorative noise.
* **Visible Trust & Scope:** Active tenant, server-derived role badges, source anchors, and claim verification statuses are always immediately readable.
* **Honest Metrics Only:** Never display placeholder or synthetic KPIs as live data; display `Not evaluated` until an actual eval run completes.
* **Accessible Dual-Encoding:** Every trust and lifecycle state pairs color with an explicit icon and text label.

### Design Tokens (Dark Theme Default; Light Mode Supported via CSS Variables)

| Token | Dark Value | Light Value | Usage |
| :--- | :--- | :--- | :--- |
| `--bg-canvas` | `#09090B` | `#FAFAFA` | Primary app background |
| `--bg-surface` | `#111114` | `#FFFFFF` | Cards, panels, drawers, sidebar |
| `--border-subtle` | `#27272A` | `#E4E4E7` | 1px structural dividers & borders |
| `--text-primary` | `#FAFAFA` | `#09090B` | Primary prose, headings |
| `--text-muted` | `#A1A1AA` | `#52525B` | Metadata, timestamps, secondary labels |
| `--status-verified` | `#10B981` | `#059669` | Verified claims, passing CI gates |
| `--status-warning` | `#F59E0B` | `#D97706` | Partially supported, conflicting evidence, non-English warning |
| `--status-error` | `#EF4444` | `#DC2626` | Denied/failed states, contradicted/unsupported (diagnostic mode) |
| `--accent-interactive` | `#3B82F6` | `#2563EB` | Active focus rings, selected citation pills |

* **Typography:** `Geist Sans` / `Inter` for UI and prose; `JetBrains Mono` for page/section anchors (`p.14`, `#sec-3`), chunk IDs, latency milliseconds, reranker diagnostics, and eval percentages.

---

## 5. Screen-by-Screen Specifications

### Screen A: Knowledge Assistant Chat (`/chat`)
Three-column responsive layout: Left Rail (`248px`) | Center Reading Pane (`max-w-3xl`) | Collapsible Right Source Inspector (`400px`). Below `1024px`, left rail and source inspector render as full-height accessible overlays.

* **Left Navigation Rail:**
  * **Identity & Scope Card (Top):** Shows active Tenant Name and read-only server-derived Role Chips (e.g., `ACME Corp` + `role:hr`). In `v1.1`, tenant selector lists only the user's verified memberships. *(Only when `APP_ENV=demo` is an isolated "Demo Persona Switcher" banner rendered with fixed synthetic identities.)*
  * **Primary Navigation:** `Chat`, `Documents`, `Evaluations`, `Jobs`.
  * **Conversation List:** Strictly scoped to `(active_tenant_id, user_id)`.
* **Center Chat Pane:**
  * **Progressive Stage Stepper (SSE):** While a query runs, displays an inline horizontal live progress bar (`Authorizing` $\rightarrow$ `Searching` $\rightarrow$ `Reranking` $\rightarrow$ `Verifying`) with real-time elapsed ms.
  * **Verified Claim Blocks:** Answers render as clean paragraphs composed of structured claims. Each claim ends with clickable monospace citation pills (`[Handbook.pdf • p.7 • ✓]`). Clicking a pill opens the Source Inspector and highlights that exact excerpt.
  * **Conflicting-Evidence Card:** When `has_conflicting_sources` is true, renders a crisp amber-bordered two-column comparison block displaying both authorized claims side-by-side with document titles, versions/upload dates, and clickable page badges so the user sees the exact policy conflict.
  * **Uniform Abstention Card:** Renders a neutral bordered card: *"No authorized sources contained sufficient evidence to answer this question."* (No existence-oracle hints.)
  * **Collapsible Pipeline & Latency Trace:** Under each assistant message, `"Inspect Pipeline"` expands to show: `Rewritten Query` (if multi-turn), `Pre-Filtered Candidates`, `Reranked Count`, `Verification Mode`, and stage-by-stage timing breakdown (`authz`, `retrieval`, `rerank`, `generate`, `verify`, `total`). Never displays unauthorized document counts or raw prompt text.
* **Right Drawer — Source Inspector:**
  * Header: Document Title, Version badge (`v2`), Anchor badge (`Page 14 of 42` or `Section: 3.2`), and explicit Citation Status (`✓ Verified` / `⚠ Conflicting`).
  * Diagnostic Note: Shows reranker score strictly labeled `Diagnostic Relevance Score (non-probabilistic)`.
  * Excerpt Card: Exact `raw_text` retrieved from PostgreSQL `document_chunks` with Prev/Next page buttons (each page click executes live server-side ACL verification).
  * Revoked/Unavailable State: Cleanly handles `404` responses without crashing or leaking existence.

### Screen B: Document & ACL Manager (`/documents`)
* **Header Bar:** Search input, Status filter (`Indexed`, `Processing`, `Failed`, `Deleting`), Role scope filter, and `"Upload Document"` primary button (Admin only).
* **Upload Modal:**
  * Drag-and-drop zone explicitly stating guardrails (`PDF, Markdown • Max 25 MB • Max 200 pages • English baseline`).
  * Required Permission Selector (assign `public` or specific tenant roles; per-user grants in `v1.1`).
  * Duplicate `content_hash` detection prompt (offer new version vs. cancel).
* **Document Table (Stacked Cards on Mobile):**
  * Columns: `Title & Version` | `Pages / Anchors` | `Chunks` | `Access Scope` (chips) | `Lifecycle Status` (icon + text badge) | `Parser` | `Updated` | `Actions`.
  * Inline error diagnostics for `failed` documents displaying exact error code (`ERR_ENCRYPTED_PDF`, `ERR_EMPTY_TEXT`) and a `"Retry"` action.
  * Admin Actions: `Edit Permissions` (shows notice: *"Permission changes apply immediately to all queries and historical citations"*), `Reindex`, `Delete` (confirmation modal noting immediate search removal + async vector purge).

### Screen C: Automated Evaluation Dashboard (`/evals`)
* **Run Status & Metadata Header:** Displays dataset version, split (`CI Smoke` vs. `Held-Out Test`), Git commit SHA, generator/reranker/runtime-verifier model versions, **independent offline judge model**, and explicit status pill (`Not evaluated` | `Running` | `Measured`).
* **Disaggregated KPI Grid (No Collapsed Composite Score):**
  1. **Security & Leakage:** Unauthorized Exposure Count (`0` target, Hard Gate badge) + Prompt Injection Hijack Count (`0` target).
  2. **Claim Grounding:** Verified Support Rate vs. Unsupported/Contradicted Rate ($\le 5\%$ target) + Partial Support Rate.
  3. **Citation Quality:** Citation Precision & Page/Anchor Accuracy ($\ge 95\%$ target).
  4. **Retrieval & Abstention:** Recall@5 ($\ge 90\%$ target) & Unanswerable Abstention Recall ($\ge 95\%$ target).
  5. **Operational:** P50 / P95 Verified Latency, Stage Feedback P95, and Avg Cost/Query.
* **Ablation Matrix Table (`E1`–`E8`):** Side-by-side comparison of Vector-Only (`E1`), Lexical-Only (`E2`), Hybrid (`E3`), +Rerank (`E4`), +Deterministic Citations (`E5`), +Verifier (`E6`), Full Hardened (`E7`), and Contextual Retrieval (`E8`).
* **Case Explorer:** Filterable by all 9 categories (`Factual`, `Exact ID`, `Multi-Hop`, `Conflicting`, `Unanswerable`, `Cross-Tenant`, `ACL Adversarial`, `Revoked Post-Index`, `Indirect Injection`). Strictly tenant-scoped; never exposes cross-tenant cases to tenant admins.

### Screen D: Jobs & Reconciliation Activity (`/jobs`)
* Live table of `ingest`, `reindex`, `delete`, and `reconcile` jobs showing current stage, attempt count, duration, structured error code, and safe `Retry` control for Tenant Admins.

---

## 6. Accessibility & Responsive Behavior

* **Keyboard Navigation:** `Cmd/Ctrl + K` focuses query input; `Tab` navigates inline citation pills; `Enter`/`Space` opens Source Inspector; `Esc` closes active drawer and restores focus to the triggering citation pill.
* **Screen-Reader Live Regions:** SSE stage updates (`Authorizing`, `Searching`, `Verifying`) announce via `aria-live="polite"` without stealing focus.
* **Reduced Motion:** Respects `prefers-reduced-motion: reduce` by disabling drawer slide transitions and shimmer animations.
* **Mobile Breakpoints:** Below `768px`, document and evaluation tables collapse into high-contrast stacked cards; navigation and Source Inspector render as accessible full-screen drawers.