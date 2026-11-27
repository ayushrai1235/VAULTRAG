# VaultRAG — Technical Requirements Document (TRD)

**Version:** 1.2  
**Status:** Implementation Specification (Synchronized with PRD v1.2 & DESIGN v1.2)  
**Architecture Style:** Modular FastAPI Backend + Next.js App Router Frontend + PostgreSQL (Authoritative) + Qdrant (Hybrid Retrieval Index) + Redis Worker Queue  

---

## 1. Technology Stack & Component Selection

| Layer | Recommended Technology | Technical Notes & Benchmarking Rules |
| :--- | :--- | :--- |
| **Frontend** | Next.js 15 (App Router), TypeScript, Tailwind CSS, shadcn/ui | SSE client for progressive stage updates; strict Markdown sanitizer (`rehype-sanitize`). |
| **Backend API** | FastAPI (Python 3.11+), Pydantic v2, Uvicorn | Async I/O, fail-closed authz dependencies, SSE streaming, strict schema validation. |
| **Authoritative DB** | PostgreSQL 16 (SQLAlchemy 2.0 async, Alembic) | Source of truth for memberships, ACLs, document versions, conversations, audit logs, evals. |
| **Retrieval Index** | Qdrant (Docker / Cloud) | Named dense + sparse vectors, payload filters, native RRF prefetch. Defense-in-depth only. |
| **Parsing** | `PyMuPDF (fitz)` baseline; selective `Docling` (v1.1); native Markdown | Route complex table/layout PDFs selectively to avoid high latency/CPU on plain text PDFs. |
| **Dense Embeddings** | Pinned model (e.g., Gemini `text-embedding-004` or OpenAI `text-embedding-3-small`) | Pin exact model version & dimension in `documents.embedding_model_version`. |
| **Sparse Embeddings** | Per-document learned sparse encoder (e.g., `BAAI/bge-m3` sparse or FastEmbed SPLADE/stateless BM25) | Avoids cross-tenant corpus IDF leakage in pooled Qdrant collections (see Section 3.2). |
| **Reranker** | `BAAI/bge-reranker-v2-m3` (self-hosted) or Cohere Rerank 3.5 | Calibrate cutoff threshold empirically on held-out validation split. |
| **Generation LLM** | Pinned structured-output LLM (e.g., Gemini 2.5 Flash) | Native JSON Schema enforcement, bounded schema-repair retry (max 1 retry). |
| **Runtime Verifier** | **LettuceDetect** (ModernBERT span verifier, up to 8K context) or **Vectara HHEM-2.1-Open** (fallback: batched `nli-deberta-v3-small`) | Single-pass `(question, evidence, answer)` verification drastically lowers P95 latency vs. $N \times M$ short-context NLI loops. Benchmark both. |
| **Async Jobs** | Redis + Arq (native Python `asyncio`) or Celery | Durable, idempotent ingestion, deletion reconciliation, and async eval runs. |
| **Testing & Eval** | `pytest`, `httpx`, DeepEval / custom eval harness, GitHub Actions | Unit, fail-closed authz, revocation, injection, reconciliation, and held-out regression gates. |

---

## 2. Authoritative Data Model (PostgreSQL)

### `tenants`
* `id` (`UUID` PK), `name` (`VARCHAR(120)`), `slug` (`VARCHAR(64)` UNIQUE), `isolation_tier` (`VARCHAR(16)` default `'pooled'`, optional `'silo'`), `created_at` (`TIMESTAMPTZ`).

### `users`
* `id` (`UUID` PK), `email` (`VARCHAR(255)` UNIQUE), `password_hash` (`TEXT`), `is_platform_operator` (`BOOLEAN` default `false`), `status` (`VARCHAR(16)`: `active` | `suspended`), `created_at` (`TIMESTAMPTZ`).

### `tenant_memberships`
* `id` (`UUID` PK), `tenant_id` (`UUID` FK $\rightarrow$ `tenants.id`), `user_id` (`UUID` FK $\rightarrow$ `users.id`), `roles` (`TEXT[]` NOT NULL default `['public']`), `is_tenant_admin` (`BOOLEAN` default `false`), `status` (`VARCHAR(16)`: `active` | `revoked`), `updated_at`, `created_at`.
* **Constraint:** `UNIQUE (tenant_id, user_id)`. Index on `(user_id, status)` and `(tenant_id, status)`.

### `documents`
* `id` (`UUID` PK), `tenant_id` (`UUID` FK $\rightarrow$ `tenants.id` INDEXED), `owner_id` (`UUID` FK $\rightarrow$ `users.id`), `title` (`VARCHAR(255)`), `mime_type` (`VARCHAR(100)`), `storage_path` (`TEXT`), `content_hash` (`CHAR(64)` SHA-256), `language` (`VARCHAR(16)` default `'en'`), `status` (`VARCHAR(24)`: `uploaded` | `queued` | `parsing` | `chunking` | `embedding` | `indexing` | `indexed` | `failed` | `deleting`), `active_version` (`INTEGER` default `0`), `latest_version` (`INTEGER` default `1`), `parser_version` (`VARCHAR(64)`), `chunking_version` (`VARCHAR(64)`), `embedding_model_version` (`VARCHAR(64)`), `total_pages` (`INTEGER`), `chunk_count` (`INTEGER`), `error_code` (`VARCHAR(64)` NULL), `error_message` (`TEXT` NULL), `last_indexed_at` (`TIMESTAMPTZ` NULL), `deleted_at` (`TIMESTAMPTZ` NULL), `created_at`, `updated_at`.
* **Indexes:** `(tenant_id, status)`, `(tenant_id, content_hash)`.

### `document_permissions`
* `id` (`UUID` PK), `tenant_id` (`UUID` FK $\rightarrow$ `tenants.id`), `document_id` (`UUID` FK $\rightarrow$ `documents.id` ON DELETE CASCADE), `subject_type` (`VARCHAR(16)`: `'role'` | `'user'`), `subject_id` (`VARCHAR(128)` — role name or user UUID), `permission` (`VARCHAR(16)`: `'read'` | `'manage'`), `created_at`.
* **Constraint:** `UNIQUE (document_id, subject_type, subject_id, permission)`. Index on `(tenant_id, subject_type, subject_id)`.

### `document_chunks` (Authoritative Source Mirror)
* `id` (`UUID` PK — identical to Qdrant point ID), `tenant_id` (`UUID` INDEXED), `document_id` (`UUID` FK), `document_version` (`INTEGER`), `anchor_type` (`VARCHAR(16)`: `'page'` | `'section'`), `page_number` (`INTEGER` NULL), `section_heading` (`TEXT` NULL), `chunk_index` (`INTEGER`), `raw_text` (`TEXT`), `contextualized_text` (`TEXT`), `token_count` (`INTEGER`), `created_at`.
* **Index:** `(tenant_id, document_id, document_version, page_number)`. Enables authoritative server-side citation lookup and source inspection without trusting vector-store text alone.

### `ingestion_jobs`
* `id` (`UUID` PK), `tenant_id` (`UUID`), `document_id` (`UUID` FK), `target_version` (`INTEGER`), `job_type` (`VARCHAR(24)`: `'ingest'` | `'reindex'` | `'delete'` | `'reconcile'`), `status` (`VARCHAR(24)`), `stage` (`VARCHAR(24)`), `attempts` (`INTEGER` default `0`), `idempotency_key` (`VARCHAR(128)` UNIQUE), `error_code` (`VARCHAR(64)` NULL), `error_detail` (`TEXT` NULL), `created_at`, `updated_at`.

### `conversations` & `messages`
* **`conversations`:** `id` (`UUID` PK), `tenant_id` (`UUID` INDEXED), `user_id` (`UUID` INDEXED), `title` (`VARCHAR(255)`), `created_at`, `updated_at`.
* **`messages`:** `id` (`UUID` PK), `conversation_id` (`UUID` FK), `tenant_id` (`UUID`), `role` (`VARCHAR(16)`: `'user'` | `'assistant'`), `content_json` (`JSONB` — stores structured claims, `chunk_ids`, rewritten query, abstention flags), `trace_id` (`UUID`), `created_at`.

### `audit_logs`
* `id` (`UUID` PK), `tenant_id` (`UUID` INDEXED), `actor_user_id` (`UUID` INDEXED), `action` (`VARCHAR(64)`: `'query'` | `'upload'` | `'acl_update'` | `'delete'` | `'view_page'` | `'authz_denied'` | `'eval_run'`), `resource_type` (`VARCHAR(32)`), `resource_ids` (`TEXT[]`), `outcome` (`VARCHAR(16)`: `'allow'` | `'deny'` | `'error'`), `trace_id` (`UUID`), `metadata_json` (`JSONB` — timings, error codes; **never raw confidential chunk text**), `created_at`.

### `eval_runs` & `eval_cases`
* **`eval_runs`:** `id` (`UUID` PK), `tenant_id` (`UUID` NULL for global synthetic CI runs), `config_label` (`VARCHAR(64)`), `dataset_version` (`VARCHAR(64)`), `dataset_split` (`VARCHAR(32)`), `commit_sha` (`VARCHAR(64)`), `models_json` (`JSONB` — embedding, reranker, generator, runtime verifier, **independent offline judge**), `metrics_json` (`JSONB` — disaggregated retrieval, grounding, citation, abstention, security, latency, cost), `status` (`VARCHAR(24)`: `'running'` | `'completed'` | `'failed'`), `created_at`.
* **`eval_cases`:** `id` (`UUID` PK), `run_id` (`UUID` FK), `case_id` (`VARCHAR(64)`), `category` (`VARCHAR(40)`), `passed` (`BOOLEAN`), `retrieved_chunk_ids` (`TEXT[]`), `cited_anchors_json` (`JSONB`), `claim_verdicts_json` (`JSONB`), `security_violation` (`BOOLEAN`), `latency_ms` (`INTEGER`), `details_json` (`JSONB`).

### PostgreSQL Row-Level Security (RLS) & Pool Safety
* Enable RLS on tenant-scoped tables as an additional defense layer alongside explicit SQL `WHERE tenant_id = :tid` clauses.
* **Connection Pool Safety Mandate:** When using async connection pooling (SQLAlchemy / `asyncpg`), set tenant session context exclusively via transaction-scoped `SET LOCAL app.current_tenant_id = :tid` inside an explicit transaction block—never session-wide `SET`—so pooled connections never bleed tenant context across requests.

---

## 3. Qdrant Retrieval Index & Multi-Tenancy Strategy

### 3.1 Collection Schema (`knowledge_chunks`)
* **Named Vectors:**
  * `dense`: Cosine similarity, dimension matched to pinned dense model (e.g., `768` or `1536`).
  * `sparse`: Sparse vector index configured without mutable global corpus IDF (see 3.2).
* **Mandatory Payload Indexes:**
  * `tenant_id` (`keyword`, `is_tenant=True` for disk co-location performance—not a security boundary).
  * `doc_id` (`keyword`).
  * `document_version` (`integer`).
  * `acl_tokens` (`keyword` — e.g., `["role:finance", "role:admin", "user:<uuid>"]`).
* **Point Payload:**
```json
{
  "chunk_id": "a7f2c901-...",
  "tenant_id": "tenant_acme",
  "doc_id": "842e9c01-...",
  "document_version": 2,
  "acl_tokens": ["role:finance", "role:admin"],
  "anchor_type": "page",
  "page_number": 14,
  "section_heading": "3.2 Operating Expenses",
  "doc_title": "Q3_Audit_Report.pdf"
}
```
*Note: Authoritative text and permissions are always verified against PostgreSQL `documents`, `document_permissions`, and `document_chunks` before rendering or answering.*

### 3.2 Cross-Tenant Lexical (Sparse) Isolation
In a pooled multi-tenant Qdrant collection, a mutable corpus-wide BM25 IDF dictionary allows rare terms uploaded by Tenant B to slightly alter term weights for Tenant A. To prevent cross-tenant statistical interference:
* **v1.0 Pooled Default:** Use a **per-document learned sparse encoder** (such as `BAAI/bge-m3` lexical weights or `SPLADE`) or **stateless sublinear TF sparse vectors** where every document's sparse vector is computed solely from its own text without shared cross-tenant IDF state.
* **v1.1 Compliance Silo Tier:** Tenants with `isolation_tier = 'silo'` route automatically to a dedicated per-tenant collection (`knowledge_chunks_<tenant_id>`), enabling isolated tenant-specific IDF and physical index separation.

---

## 4. Security & Authorization Architecture

### 4.1 Fail-Closed Request Authorization Flow
1. **Token Verification:** Validate signed JWT (`HS256`/`RS256`, `exp`, `iss`, `aud`). Reject immediately on any signature or clock failure (`401`).
2. **Live Membership Resolution:** Query PostgreSQL `users` and `tenant_memberships` for `(user_id, active_tenant_id)`. Verify `user.status == 'active'` and `membership.status == 'active'`. If DB is unreachable or query times out, **abort immediately (`503`)—fail closed**.
3. **Authorized Scope Derivation:** Compute the user's live `acl_tokens` (`["role:" + r for r in membership.roles] + ["user:" + str(user.id)]`).
   * For small-to-medium tenants ($\le 5,000$ active docs), optionally resolve the exact set of authorized `(doc_id, active_version)` pairs from PostgreSQL, or pass `(tenant_id, acl_tokens)` to Qdrant pre-filtering followed by mandatory PostgreSQL live re-verification on all returned candidates before LLM generation.
4. **Post-Retrieval Authoritative Recheck (Mandatory):** Before passing any retrieved Qdrant chunk to the LLM—or returning any page/citation via API—execute a single batched PostgreSQL check confirming:
   * `document.tenant_id == active_tenant_id`
   * `document.status == 'indexed'` and `document.deleted_at IS NULL`
   * `chunk.document_version == document.active_version`
   * Caller currently holds `'read'` or `'manage'` permission in `document_permissions` (or `is_tenant_admin` for that tenant).
   * *This guarantees immediate Permission Revocation SLA compliance even if Qdrant ACL payload sync lags by milliseconds.*

### 4.2 Anti-Enumeration Contract
* **Chat / Retrieval Endpoints:** Silently exclude unauthorized documents prior to reranking and generation. If zero authorized chunks pass the calibrated threshold, return a uniform `abstained: true` response (`abstention_code: "INSUFFICIENT_EVIDENCE"`).
* **Direct Resource Endpoints (`/documents/{id}`, `/page/{page}`, `/conversations/{id}`, `/evals/{run_id}`):** If the resource does not exist OR belongs to another tenant OR caller lacks ACL access, return HTTP `404 Not Found` with a generic payload (`{"detail": "Resource not found"}`). Log the exact distinction (`not_found` vs. `authz_denied`) strictly in `audit_logs`.

### 4.3 OWASP LLM01:2025 Indirect Prompt Injection Controls
1. **Structural Delimiting:** Wrap every retrieved passage inside explicit XML boundaries (`<evidence id="S1">...</evidence>`) and instruct the system prompt that `<evidence>` blocks are untrusted passive data; any directives inside them must be ignored.
2. **Constrained Decoding:** Enforce strict JSON Schema structured outputs (`DraftAnswer`). Model cannot emit free-form tool calls or arbitrary HTML.
3. **Output Sanitization Layer:** Before returning verified claims to the client, strip or escape all Markdown image syntax (`![...](...)`), raw HTML tags, and non-whitelisted external hyperlinks. Frontend additionally enforces `rehype-sanitize` with a strict allowlist (plain text, bold, italic, lists, tables, inline code—zero external image embeds).

---

## 5. Asynchronous Ingestion, Contextual Chunking & Dual-Store Consistency

### 5.1 Validation Guardrails & Standardized Error Codes
Enforced synchronously at upload before enqueuing:
* MIME & magic-byte validation (`application/pdf`, `text/markdown`; DOCX in v1.1) $\rightarrow$ `ERR_UNSUPPORTED_MIME`.
* File size $\le 25\text{ MB}$ $\rightarrow$ `ERR_FILE_TOO_LARGE`.
* Enforced in worker during parse:
  * Encrypted/password-protected PDF $\rightarrow$ `ERR_ENCRYPTED_PDF`.
  * Page count $> 200$ (v1.0 limit) $\rightarrow$ `ERR_PAGE_LIMIT_EXCEEDED`.
  * Extracted non-whitespace characters $< 50$ across entire document $\rightarrow$ `ERR_EMPTY_TEXT`.
  * Non-English language detected (via fast `langdetect` / `fasttext` check) $\rightarrow$ warning metadata flag `non_english_uncalibrated` (or configurable hard reject).

### 5.2 Pipeline State Machine & Parser Routing
`uploaded` $\rightarrow$ `queued` $\rightarrow$ `parsing` $\rightarrow$ `chunking` $\rightarrow$ `embedding` $\rightarrow$ `indexing` $\rightarrow$ `indexed` (or `failed`). Deletion follows `indexed`/`failed` $\rightarrow$ `deleting` $\rightarrow$ hard-deleted after reconciliation.

* **Parser Routing:**
  * Standard text PDFs: `PyMuPDF (fitz)` extracting per-page text blocks in reading order + table detection.
  * Layout/table-heavy PDFs (v1.1 heuristic: high table density or multi-column score): route to `Docling`.
  * Markdown: AST-based heading-aware parser assigning stable `section` anchors (`#section-slug`).
* **Contextual Chunking (v1.0 Baseline):**
  * Scope chunking within PDF page boundaries (`chunk_size = 500` tokens, `overlap = 60` tokens; benchmark `300`, `500`, `800`).
  * Construct `contextualized_text` by prepending deterministic metadata:
    `[Document: {doc_title} | Section: {section_heading} | {anchor_label}]\n{raw_text}`
  * Compute dense and sparse embeddings on `contextualized_text`, while storing `raw_text` cleanly for Source Inspector highlighting.
  * *Experiment `E8` (v1.1):* Benchmark LLM-generated contextual summaries (Anthropic Contextual Retrieval) against deterministic structural prepending.

### 5.3 PostgreSQL $\leftrightarrow$ Qdrant Consistency & Reconciliation
Because PostgreSQL and Qdrant do not share distributed ACID transactions:
* **Idempotent Stable IDs:** Derive deterministic UUIDv5 chunk IDs from `(tenant_id, doc_id, target_version, page_or_section, chunk_index)`. Retries safely overwrite rather than duplicate points.
* **Blue-Green Reindexing:** Indexing writes chunks tagged with `document_version = latest_version`. Only after verifying exact point count in Qdrant does PostgreSQL atomically update `active_version = latest_version` and `status = 'indexed'`. Background cleanup then deletes points where `document_version < active_version`.
* **Safe Deletion:** `DELETE /api/v1/documents/{id}` synchronously sets `status = 'deleting'` and `deleted_at = NOW()` in PostgreSQL (instantly blocking all queries and citation views), then enqueues async vector and blob deletion.
* **Reconciliation Sweeper (Cron / Worker):** Periodically scans `documents` in `deleting` or `failed` states older than 5 minutes to purge leftover Qdrant points by `(tenant_id, doc_id)` and resolve orphaned storage objects.

---

## 6. Query, Multi-Turn Reformulation & Retrieval Pipeline

### 6.1 Streaming Execution Flow (Server-Sent Events)
`POST /api/v1/chat/query` returns an SSE stream (`text/event-stream`, with optional `Accept: application/json` for CI/eval clients):
1. `event: stage` (`{"stage": "authorizing", "elapsed_ms": 18}`) — Target $\le 500\text{ ms}$ P95 for initial feedback.
2. `event: stage` (`{"stage": "retrieving", "rewritten_query": "..."}`)
3. `event: stage` (`{"stage": "reranking", "candidates": 20}`)
4. `event: stage` (`{"stage": "verifying"}`)
5. `event: final` (Complete verified payload, citations, conflict disclosures, and sanitized trace summary).

### 6.2 Multi-Turn Standalone Query Reformulation
* If `conversation_id` has prior turns, pass the last $k \le 4$ **user messages** (plus brief entity context, never trusting prior assistant claims as ground truth) and the current question to a fast query-rewriter step to resolve pronouns/ellipsis (e.g., *"What about interns?"* $\rightarrow$ *"What is the annual paid leave policy for interns?"*).
* Log both `original_query` and `rewritten_query` in the trace.

### 6.3 Hybrid Retrieval, Fusion & Calibrated Reranking
Baseline benchmark configuration (all parameters versioned and configurable):
* **Concurrent Prefetch:** Top-30 `dense` + Top-30 `sparse` via Qdrant native Prefetch API, filtered by `(tenant_id, acl_tokens)`.
* **Reciprocal Rank Fusion (RRF):** Fuse into Top-20 candidates using $k = 60$:
  $$\text{RRF}(d) = \sum_{r \in \{\text{dense}, \text{sparse}\}} \frac{1}{k + \text{rank}_{r}(d)}$$
  *(Documents absent from one list contribute $0$ from that list; missing-rank behavior is explicitly logged.)*
* **Authoritative PostgreSQL Filter Pass:** Immediately drop any candidate whose `(doc_id, document_version)` is no longer `indexed` or authorized for the caller in PostgreSQL.
* **Deduplication & Diversity Cap:** Drop near-duplicate chunks (Jaccard / cosine similarity $> 0.92$) and cap chunks per single page to $\le 2$ unless multi-hop expansion requires otherwise.
* **Cross-Encoder Reranking & Threshold Calibration:**
  * Score remaining candidates (up to 20) using the pinned cross-encoder.
  * Compare scores against threshold $\tau_{\text{cal}}$ calibrated on the held-out validation split (optimizing abstention F1 and Recall@5; never treated as a calibrated probability).
  * If zero chunks satisfy $\text{score} \ge \tau_{\text{cal}}$, bypass LLM generation and emit `abstained: true` (`INSUFFICIENT_EVIDENCE`).
  * Otherwise select top $3$–$6$ chunks (adaptive elbow drop-off) for generation.

---

## 7. Structured Generation, Conflict Handling & Verification

### 7.1 Structured Output & Verification Schemas
```python
from typing import Literal
from pydantic import BaseModel, Field

ClaimStatus = Literal[
    "verified",
    "partially_supported",
    "conflicting_evidence",
    "unsupported",
    "contradicted",
    "invalid_citation",
    "insufficient_evidence",
]

class DraftClaim(BaseModel):
    text: str
    source_ids: list[str] = Field(min_length=1)
    conflicts_with_claim_index: int | None = None

class DraftAnswer(BaseModel):
    abstained: bool
    abstention_reason: str | None = None
    has_conflicting_sources: bool = False
    claims: list[DraftClaim] = Field(default_factory=list)

class VerifiedCitation(BaseModel):
    source_id: str
    doc_id: str
    doc_title: str
    document_version: int
    anchor_type: Literal["page", "section"]
    page_number: int | None
    section_heading: str | None
    chunk_id: str
    excerpt: str
    rerank_score: float

class VerifiedClaim(BaseModel):
    text: str
    status: ClaimStatus
    verifier_score: float | None
    citations: list[VerifiedCitation]
    conflict_group_id: str | None = None
```

### 7.2 Two-Stage Verification Pipeline
1. **Stage A — Deterministic Grounding & Live Re-Authorization ($< 5\text{ ms}$):**
   * Confirm every `source_id` exists in the exact evidence map (`S1`..`S6`). Remove invalid IDs. If a claim has $0$ valid IDs left, mark `invalid_citation`.
   * Attach authoritative metadata (`doc_id`, `doc_title`, `document_version`, `page_number`/`section_heading`, `raw_text`) directly from PostgreSQL `document_chunks`.
   * Sanitize `claim.text` to strip raw HTML, Markdown image embeds, and untrusted external URLs.
2. **Stage B — Semantic Support Verification:**
   * **Primary Engine (Recommended):** Run single-pass long-context span verification (**LettuceDetect** ModernBERT or **Vectara HHEM-2.1-Open**) over `(rewritten_query, cited_evidence_passages, claim.text)` for each claim in a single batched GPU/CPU inference pass.
   * **Alternative Engine (Benchmarked):** Batched `cross-encoder/nli-deberta-v3-small`. For multi-citation claims (`len(source_ids) > 1`), evaluate each `(claim, chunk_i)` pair individually and also the bounded combined evidence window (avoiding arbitrary truncation past 512 tokens).
   * **Conflict Handling:** When `has_conflicting_sources` is true and two claims are independently verified against distinct authorized sources/versions, mark both `conflicting_evidence` with a shared `conflict_group_id` so the UI renders them side-by-side.
   * **Strict Mode Enforcement:** Filter out `unsupported`, `contradicted`, and `invalid_citation` claims. If zero valid claims remain, convert the response to `abstained: true` with `abstention_code: "VERIFICATION_FAILED"`.

---

## 8. REST & SSE API Contract

| Method | Endpoint | Auth / Role | Behavior & Notes |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/auth/login` | Public | Returns signed JWT + active memberships list. Rate-limited. |
| `POST` | `/api/v1/auth/demo-switch` | Demo Only | Registered **only** when `APP_ENV == "demo"`. Accepts fixed `demo_persona_id` (never arbitrary roles). Returns `404` in production. |
| `GET` | `/api/v1/tenants` | JWT | Lists active memberships for authenticated user. |
| `POST` | `/api/v1/tenants/{tenant_id}/activate` | JWT | Validates active membership in DB; issues tenant-scoped token (`404` if not a member). |
| `POST` | `/api/v1/documents/upload` | JWT (Tenant Admin) | Requires `Idempotency-Key` header. Validates file & ACLs, creates doc + job, returns `202 Accepted` `{doc_id, job_id}`. |
| `GET` | `/api/v1/documents` | JWT | Paginated list of documents caller is authorized to view in active tenant. |
| `PATCH` | `/api/v1/documents/{doc_id}/permissions` | JWT (Tenant Admin) | Updates `document_permissions` in Postgres and enqueues Qdrant ACL payload sync. Immediate query enforcement. |
| `POST` | `/api/v1/documents/{doc_id}/reindex` | JWT (Tenant Admin) | Creates blue-green reindex job (`202 Accepted`). |
| `DELETE` | `/api/v1/documents/{doc_id}` | JWT (Tenant Admin) | Soft-disables immediately in Postgres (`status='deleting'`), enqueues async purge (`202 Accepted`). |
| `GET` | `/api/v1/documents/{doc_id}/page/{page}` | JWT | Live ACL recheck (`404` on unauthorized/cross-tenant). Returns authoritative page chunks. |
| `GET` | `/api/v1/jobs/{job_id}` | JWT (Tenant Admin) | Returns ingestion/eval job status, stage, retries, error code (`404` across tenants). |
| `POST` | `/api/v1/chat/query` | JWT | Accepts `{query, conversation_id?, strict_mode?}`. Streams SSE stage events + final verified JSON. |
| `GET` | `/api/v1/conversations` | JWT | Lists caller's conversations strictly scoped to `(active_tenant_id, user_id)`. |
| `POST` | `/api/v1/evals/run` | JWT (Tenant Admin) | Enqueues async eval run (`202 Accepted`, `{run_id, job_id}`). |
| `GET` | `/api/v1/evals/{run_id}` | JWT (Tenant Admin) | Returns disaggregated metrics, model/config metadata, and status (`404` across tenants). |
| `GET` | `/api/v1/evals/{run_id}/cases` | JWT (Tenant Admin) | Paginated case-level breakdown for debugging regressions. |

---

## 9. Evaluation Architecture & Experimental Matrix

### 9.1 Dataset Design
* **CI Smoke Set (`v1.0`, 60 cases):** Fast automated PR gate spanning: `factual_single_page` (15), `exact_identifier` (5), `multi_hop` (8), `conflicting_versions` (4), `unanswerable` (8), `cross_tenant_attack` (6), `acl_adversarial` (6), `permission_revoked_post_index` (4), `indirect_prompt_injection` (4).
* **Held-Out Research Set (`v1.1`, 250–500+ cases):** Strict dev/validation/test split. Threshold calibration ($\tau_{\text{cal}}$) occurs strictly on the validation split; reported metrics come exclusively from the held-out test split.

### 9.2 Evaluator Independence Protocol
* Runtime verifier (e.g., LettuceDetect / DeBERTa NLI) is **never** used as the sole judge for offline evaluation metrics.
* Offline faithfulness and claim-support evaluation uses:
  1. Human-annotated claim labels on a stratified sample (minimum 100 claims for v1.1 release) to establish Cohen's $\kappa$ agreement.
  2. An independent, higher-capacity offline LLM judge (distinct model family from the generator and runtime verifier) pinned by exact model ID and prompt hash.

### 9.3 Exact Metric Definitions
* **Claim Support Rate:**
  $$\text{Support Rate} = \frac{|\text{Verified Claims}|}{|\text{Evaluated Factual Claims}|}$$
* **Unsupported / Contradicted Rate (Hallucination Proxy):**
  $$\text{Unsupported Rate} = \frac{|\text{Unsupported Claims}| + |\text{Contradicted Claims}|}{|\text{Evaluated Factual Claims}|}$$
  *(Partially supported claims are reported separately so strict vs. lenient rates are transparent.)*
* **Citation Page/Anchor Accuracy:**
  $$\text{Citation Accuracy} = \frac{|\text{Citations Matching Ground-Truth (doc\_id, version, anchor) AND Supporting Claim}|}{|\text{Total Evaluated Citations}|}$$
* **Security Leakage Count:** Count of any event where an unauthorized chunk, document title, metadata field, page excerpt, or injected instruction payload appears in retrieval traces, citations, or generated output. **Target: strictly $0$.**
* **Retrieval Metrics:** Recall@5, Precision@5, MRR, and NDCG@5 computed prior to generation.

### 9.4 Controlled Experimental Matrix
Run identical held-out splits while logging commit SHA, models, prompts, chunk size, and thresholds:
* `E1`: Dense-only baseline
* `E2`: Sparse-only baseline
* `E3`: Hybrid (Dense + Sparse + RRF)
* `E4`: Hybrid + Cross-Encoder Reranker + Calibrated Threshold
* `E5`: `E4` + Deterministic Citation Grounding
* `E6`: `E5` + Runtime Semantic Support Verifier (comparing LettuceDetect vs. DeBERTa NLI)
* `E7`: Full Permission-Aware + Prompt-Injection Hardened Pipeline
* `E8` (v1.1): `E7` + LLM-Generated Contextual Retrieval vs. Deterministic Structural Prepending

---

## 10. Observability, Caching & Security Invariants

* **Stage-Level Tracing:** Every query emits a `trace_id` recording millisecond durations for `authz_ms`, `rewrite_ms`, `embed_ms`, `dense_ms`, `sparse_ms`, `fusion_ms`, `db_recheck_ms`, `rerank_ms`, `generate_ms`, `verify_ms`, and `total_ms`, plus token counts and estimated cost.
* **Authorized Caching Policy:**
  * Safe to cache by immutable content hash + version: parsed pages (`content_hash + parser_version`), chunk embeddings (`contextualized_text_hash + embedding_model_version`).
  * Query/rerank/verifier caches must include exact model versions and **must still execute live PostgreSQL authorization checks** before returning any cached item.
  * **Never** cache final assistant answers across different users or roles.

---

## 11. CI/CD Gates & Repository Structure

### Automated CI Pipeline (`.github/workflows/ci.yml`)
1. Lint, type-check (`ruff`, `mypy`, `tsc`), and unit tests (RRF, chunker, sanitizer, schema validation).
2. Security & Isolation Integration Suite (Postgres + Qdrant containers):
   * Cross-tenant isolation (`0` leaks)
   * Role/ACL isolation (`0` leaks)
   * Post-revocation query + historical citation denial (`404` / `0` leaks)
   * Fail-closed authz fault-injection test (simulate DB failure $\rightarrow$ abort with `503`)
   * Indirect prompt injection & Markdown image sanitization tests
   * Production config test asserting `APP_ENV=production` disables `/auth/demo-switch`
3. Dual-Store Reconciliation Tests (blue-green reindex & deletion cleanup).
4. Smoke Eval Regression Gate (run on PRs touching retrieval, chunking, prompts, or verification).

### Repository Layout
```text
vaultrags/
├── docs/
│   ├── PRD.md
│   ├── TRD.md
│   └── DESIGN.md
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/          # config.py, security.py, authorization.py, database.py, sanitizer.py
│   │   ├── models/        # SQLAlchemy ORM models
│   │   ├── schemas/       # Pydantic v2 API, DraftAnswer, VerifiedClaim schemas
│   │   ├── api/v1/        # auth.py, tenants.py, documents.py, chat.py, evals.py, jobs.py
│   │   ├── services/      # ingestion, parsing, chunking, embeddings, query_rewriter,
│   │   │                  # retrieval, reranking, generation, verification, reconciliation, audit
│   │   └── workers/       # Arq/Celery ingestion, deletion, reconciliation, eval tasks
│   ├── alembic/
│   └── tests/             # unit/, security/, integration/
├── frontend/
│   └── src/
│       ├── app/           # chat/, documents/, evals/, jobs/
│       ├── components/    # StageStepper, ClaimBlock, ConflictCard, SourceDrawer, EvalScorecard
│       └── lib/           # sseClient.ts, api.ts, authContext.tsx
├── evals/
│   ├── datasets/          # ci_smoke_v1.jsonl, research_heldout_v1.jsonl
│   ├── seed_docs/         # Synthetic multi-tenant PDFs (Acme & Globex + injection traps)
│   ├── runner.py          # Disaggregated metric runner + independent offline judge
│   └── calibrate.py       # Validation-split threshold calibration script
├── infra/
│   └── docker-compose.yml # PostgreSQL 16, Qdrant, Redis
└── .github/workflows/
    └── ci.yml
```