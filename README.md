<div align="center">

# VaultRAG

### **Authorization-First, Multi-Tenant Verifiable RAG with PostgreSQL `FORCE RLS`, Pre-Filtered Hybrid Retrieval, and Two-Stage Claim Verification**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](backend/pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=for-the-badge&logo=fastapi&logoColor=white)](backend/app/main.py)
[![Next.js 15](https://img.shields.io/badge/Next.js-15%20App%20Router-09090B?style=for-the-badge&logo=nextdotjs&logoColor=white)](frontend/package.json)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16%20%2B%20FORCE%20RLS-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](backend/alembic/versions/0001_initial_schema.py)
[![Qdrant v1.12.1](https://img.shields.io/badge/Qdrant-v1.12.1%20Hybrid-DC244C?style=for-the-badge)](infra/docker-compose.yml)
[![pytest 48 passed](https://img.shields.io/badge/pytest-48%20passed-10B981?style=for-the-badge)](backend/tests)

[Overview & Contributions](#1-research-overview--core-contributions) · [Architecture Diagrams](#2-system-architecture--pipeline-diagrams) · [Security Model](#3-security-threat-model--working-capabilities) · [Formulation](#4-mathematical-formulation--metric-definitions) · [Evaluations](#5-evaluation-methodology-model-profiles--results) · [Quickstart](#6-reproducibility--quickstart-guide) · [API & CI](#7-api-surface-ci-gates--repository-layout) · [Citation](#8-limitations-future-work--citation)

</div>

---

## Abstract

Enterprise Retrieval-Augmented Generation (RAG) systems frequently fail along five coupled reliability and security axes: **(1) cross-tenant data leakage** in shared vector indices, **(2) stale vector exposure** after document deletion or ACL revocation, **(3) unverifiable or misattributed page citations**, **(4) indirect prompt injection** hidden inside retrieved documents (OWASP LLM01), and **(5) circular self-grading** where a verifier evaluates its own predictions. **VaultRAG** resolves these failure modes through a fail-closed, authorization-first architecture pairing non-superuser PostgreSQL 16 Row-Level Security (`FORCE ROW LEVEL SECURITY` via `vaultrag_app`) with Qdrant dense+sparse pre-filtered search and a mandatory post-retrieval PostgreSQL permission recheck on every chunk and page inspection. To guarantee grounded generation and calibrated abstention, VaultRAG introduces sliding-window cross-encoder scoring against an empirically calibrated logit threshold ($\tau_{\text{cal}}$), `<evidence>` XML data isolation with dual-layer HTML/Markdown sanitization (`sanitize_llm_output` + `rehype-sanitize`), and two-stage deterministic + NLI claim verification audited offline by an independent judge (`EVAL_JUDGE_MODEL != VERIFIER_MODEL`).

---

## 1. Research Overview & Core Contributions

| Research Pillar | Failure Mode Addressed | VaultRAG Architectural Contribution | Implementation |
|---|---|---|---|
| **Zero-Trust Multi-Tenant AuthZ** | Cross-tenant vector leakage, DB fail-open, resource enumeration | Non-superuser `vaultrag_app` with `FORCE ROW LEVEL SECURITY`, Qdrant `tenant_id` + `acl_tokens` pre-filtering, mandatory live PG `batch_filter_chunks`, `503` fail-closed timeout (`3.0s`), uniform `404` anti-enumeration. | [`authorization.py`](backend/app/core/authorization.py), [`0001_initial_schema.py`](backend/alembic/versions/0001_initial_schema.py) |
| **Dual-Store Consistency** | Ghost vectors after delete, stale chunks after ACL edits or reindex | Deterministic UUIDv5 chunk IDs, blue-green `active_version` Qdrant indexing with exact count verification, immediate PG-backed revocation, and 5-minute per-tenant Arq `reconcile` cron. | [`indexing.py`](backend/app/services/indexing.py), [`reconciliation.py`](backend/app/workers/reconciliation.py) |
| **Calibrated Grounding & Injection Defense** | Long-page truncation, uncalibrated thresholds, OWASP LLM01 exfiltration | Overlapping windowed reranking (`180` words, stride `90`) with $\tau_{\text{cal}}=-2.5$, sentence-aligned NLI Stage B windows, `<evidence>` XML tags, strict `DraftAnswer` schema, and `rehype-sanitize`. | [`reranking.py`](backend/app/services/reranking.py), [`verification.py`](backend/app/services/verification.py), [`sanitizer.py`](backend/app/core/sanitizer.py) |
| **Controlled Ablation & Evaluator Independence** | Circular self-grading, unverified performance claims | Disaggregated 8-mode ablation flag (`E1–E8`) where security is never ablated, 60-case 9-category suite (`ci_smoke_v1.jsonl`), validation split $\tau_{\text{cal}}$ sweep, and hard assertion `EVAL_JUDGE_MODEL != VERIFIER_MODEL`. | [`orchestrator.py`](backend/app/services/orchestrator.py), [`runner.py`](evals/runner.py), [`calibrate.py`](evals/calibrate.py) |

> [!IMPORTANT]
> **Security Is Never Ablated:** Across all eight experimental pipeline configurations (`E1` through `E8`), PostgreSQL RLS, Qdrant tenant/ACL pre-filtering, post-retrieval PostgreSQL `batch_filter_chunks`, and output sanitization remain unconditionally enabled. Only retrieval legs, reranking, and grounding/NLI stages vary.

---

## 2. System Architecture & Pipeline Diagrams

### 2.1 Full-Stack Multi-Tenant System Architecture

```mermaid
flowchart TB
    classDef ui fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#f8fafc
    classDef api fill:#064e3b,stroke:#10b981,stroke-width:2px,color:#f8fafc
    classDef store fill:#1e1b4b,stroke:#818cf8,stroke-width:2px,color:#f8fafc
    classDef worker fill:#27272a,stroke:#f59e0b,stroke-width:2px,color:#f8fafc

    subgraph Tier1["Tier 1 — Next.js 15 Workspace Client (App Router)"]
        direction LR
        UI_App["4 Workspace Screens\n/chat · /documents · /jobs · /evals"]:::ui
        UI_Sec["fetch() SSE + SafeMarkdown\n(rehype-sanitize Strict Schema)"]:::ui
    end

    subgraph Tier2["Tier 2 — FastAPI Control, AuthZ & Query Plane (app/main.py)"]
        direction LR
        API_Auth["Auth & Tenant Context\nJWT + httpOnly Cookie"]:::api
        API_Docs["Documents & Live ACL API\nMagic-Byte · SHA-256 · /page"]:::api
        API_Orch["QueryOrchestrator (E1-E8)\nRewrite · Hybrid · Rerank · Verify"]:::api
    end

    subgraph Tier3["Tier 3 — Authoritative & Vector Storage Plane"]
        direction LR
        PG["PostgreSQL 16 (vaultrag_app)\nFORCE ROW LEVEL SECURITY"]:::store
        QD["Qdrant v1.12.1 (knowledge_chunks)\nDense Cosine + Sparse BM25 + ACLs"]:::store
        FS["Local Object Storage\nSTORAGE_DIR / tenant / doc"]:::store
    end

    subgraph Tier4["Tier 4 — Redis + Arq Async Workers & Offline Eval Plane"]
        direction LR
        W_Ing["Ingestion & ACL Sync Workers\nParse · Chunk · Embed · Index"]:::worker
        W_Rec["5-Min Reconciliation Cron\nPer-Tenant RLS Drift Sweeper"]:::worker
        W_Eval["EvalRunner & Calibrate\n60-Case Suite (Judge != Verifier)"]:::worker
    end

    UI_App --> UI_Sec --> API_Orch
    UI_App -->|"Cookies & Bearer JWT"| API_Auth
    UI_App --> API_Docs

    API_Auth -->|"set_user / tenant GUC"| PG
    API_Docs -->|"Metadata & ACLs"| PG
    API_Docs -->|"PDF / MD Bytes"| FS
    API_Docs -->|"Enqueue Jobs"| W_Ing

    API_Orch -->|"batch_filter_chunks + raw_text"| PG
    API_Orch -->|"Pre-Filtered Hybrid Search"| QD

    W_Ing --> PG
    W_Ing --> QD
    W_Ing --> FS
    W_Rec -->|"set_tenant_context Loop"| PG
    W_Rec --> QD
    W_Rec --> FS
    W_Eval --> API_Orch
    W_Eval --> PG
```

### 2.2 End-to-End Query Security & Two-Stage Verification Sequence

```mermaid
sequenceDiagram
    autonumber
    actor U as Client (/chat SSE)
    participant O as QueryOrchestrator
    participant PG as PostgreSQL 16 (FORCE RLS)
    participant Q as Qdrant Index
    participant ML as CrossEncoder + Gemini LLM
    participant V as Stage A & Stage B Verifiers

    U->>O: POST /api/v1/chat/query (Bearer JWT, strict_mode=true)
    O->>PG: resolve_membership() + compute_acl_tokens() [timeout 3.0s]
    alt DB timeout or error
        PG-->>O: Error / Timeout
        O-->>U: HTTP 503 AUTHZ_UNAVAILABLE (Fail-Closed)
    end
    O-->>U: SSE event: stage {authorizing}

    O->>PG: Fetch last k<=4 USER messages (never assistant answers)
    O->>ML: Multi-turn standalone query reformulation (if conversation exists)
    O-->>U: SSE event: stage {retrieving, rewritten_query}

    par Concurrent Hybrid Retrieval
        O->>ML: Embed query dense + stateless sparse
        ML-->>O: Dense (384d/1024d) + Sparse BM25 vector
    end
    O->>Q: query_points (Pre-filter: tenant_id + acl_tokens) -> RRF (k=60)
    Q-->>O: Top-N candidate IDs

    Note over O,PG: Mandatory Post-Retrieval AuthZ Recheck (Always On in E1-E8)
    O->>PG: batch_filter_chunks() + hydrate DocumentChunk.raw_text
    PG-->>O: Currently indexed, non-deleted, active-version authorized chunks

    O-->>U: SSE event: stage {reranking, candidates}
    O->>ML: Jaccard dedup (<=0.92) + Windowed CrossEncoder (180w windows)
    ML-->>O: Ranked scores gated by score >= tau_cal (-2.5)

    alt 0 chunks pass tau_cal
        O-->>U: SSE event: final {abstained: true, code: INSUFFICIENT_EVIDENCE}
    else 1..6 chunks selected
        O-->>U: SSE event: stage {verifying}
        O->>ML: Prompt Gemini with untrusted <evidence id="S..."> XML blocks
        ML-->>O: Structured DraftAnswer JSON (claims + source_ids + conflict links)
        O->>V: Stage A (PG citation recheck + sanitize_llm_output)
        O->>V: Stage B (Sentence-window NLI entailment/contradiction + conflict grouping)
        V-->>O: (kept_claims, suppressed_claims)
        alt strict_mode=true and kept_claims is empty
            O-->>U: SSE event: final {abstained: true, code: VERIFICATION_FAILED}
        else Verified claims available
            O->>PG: Save Message + redacted AuditLog (no excerpt/raw_text)
            O-->>U: SSE event: final {VerifiedAnswer + PipelineTrace}
        end
    end
```

### 2.3 Two-Stage Claim Verification & Strict Abstention Gates

```mermaid
flowchart TB
    classDef gate fill:#064e3b,stroke:#10b981,stroke-width:2px,color:#f8fafc
    classDef warn fill:#451a03,stroke:#f59e0b,stroke-width:2px,color:#f8fafc
    classDef err fill:#450a0a,stroke:#ef4444,stroke-width:2px,color:#f8fafc
    classDef neutral fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#f8fafc

    C0["DraftClaim from Gemini\ntext + source_ids + conflicts_with_claim_index"]:::neutral
    SA["Stage A: DeterministicVerifier\nVerify source_ids vs active PG chunks\nApply sanitize_llm_output()"]:::neutral
    SB["Stage B: SemanticVerifier (NLI)\nNormalize PDF line breaks\n1/2/4-sentence + 140w windows"]:::neutral

    C0 --> SA
    SA -->|"Invalid source_id or revoked ACL"| Inv["invalid_citation"]:::err
    SA -->|"Valid authorized citation"| SB

    SB -->|"contra > 0.7 and contra > entail"| Con["contradicted"]:::err
    SB -->|"entail > 0.8 + conflict link"| Conf["conflicting_evidence"]:::warn
    SB -->|"entail > 0.8"| Ver["verified"]:::gate
    SB -->|"0.5 < entail <= 0.8"| Part["partially_supported"]:::warn
    SB -->|"entail <= 0.5"| Unsup["unsupported"]:::err

    Inv & Con & Unsup -->|"strict_mode = True"| Drop["Moved to suppressed_claims\n(If 0 kept -> VERIFICATION_FAILED)"]:::err
    Conf & Ver & Part --> Keep["Emitted in VerifiedAnswer.claims\nRendered with Citation Pills"]:::gate
```

### 2.4 Blue-Green Document Ingestion & 5-Minute Reconciliation Lifecycle

```mermaid
flowchart LR
    classDef ingest fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#f8fafc
    classDef promote fill:#064e3b,stroke:#10b981,stroke-width:2px,color:#f8fafc
    classDef cron fill:#451a03,stroke:#f59e0b,stroke-width:2px,color:#f8fafc

    subgraph Stage1["1. Validate & Parse"]
        direction TB
        Up["Upload API\nIdempotency-Key + Magic Bytes\n<= 25 MB, <= 200 pages"]:::ingest
        Parse["PyMuPDF / Markdown-it\nReading-Order & Langdetect"]:::ingest
        Up --> Parse
    end

    subgraph Stage2["2. Chunk & Embed"]
        direction TB
        Chunk["Page-Bounded Chunking\n500 tokens, 60 overlap\nUUIDv5 Deterministic IDs"]:::ingest
        Emb["Concurrent Embedding\nDense Cosine + BM25 Sparse"]:::ingest
        Chunk --> Emb
    end

    subgraph Stage3["3. Blue-Green Index & Promote"]
        direction TB
        Idx["Qdrant Upsert (target_version)\nVerify count(exact=True)"]:::promote
        Prom["Atomic PG Promotion\nUpdate active_version\nPurge versions < active"]:::promote
        Idx --> Prom
    end

    subgraph Stage4["4. 5-Min Cron Reconciler"]
        direction TB
        Cron["Per-Tenant RLS Loop\nPurge 'deleting' > 5m\nClean failed & stale vectors"]:::cron
    end

    Stage1 --> Stage2 --> Stage3 --> Stage4
```

---

## 3. Security Threat Model & Working Capabilities

### 3.1 Multi-Tenant & RBAC Security Layer
- **Non-Superuser PostgreSQL RLS (`vaultrag_app`):** Runtime connections via `DATABASE_URL` run strictly as the non-superuser role `vaultrag_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE`), initialized by [`00-create-app-role.sh`](infra/postgres-init/00-create-app-role.sh). Migration [`0001_initial_schema.py`](backend/alembic/versions/0001_initial_schema.py) applies `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` to `tenant_memberships`, `documents`, `document_permissions`, `document_chunks`, `ingestion_jobs`, `conversations`, `messages`, `audit_logs`, `eval_runs`, and `eval_cases`. `users` and `tenants` remain readable for login/membership discovery; `tenant_memberships` isolates by `tenant_id = current_setting('app.current_tenant_id', true)` or `user_id = current_setting('app.current_user_id', true)`.
- **Dual-Layer Retrieval Authorization:** [`RetrievalService`](backend/app/services/retrieval.py) pushes `tenant_id` and `acl_tokens` (`MatchAny`) down into Qdrant's HNSW/sparse search, and [`AuthorizationService.batch_filter_chunks`](backend/app/core/authorization.py) re-validates every candidate `(chunk_id, doc_id, document_version)` directly against PostgreSQL before text hydration or LLM generation.
- **Fail-Closed Outage Protection:** Live authorization queries (`resolve_membership`, `check_document_access`, `batch_filter_chunks`, `get_current_user`) execute inside `asyncio.wait_for(..., timeout=settings.DB_AUTHZ_TIMEOUT_SECONDS)` (`3.0s`). Any timeout, `SQLAlchemyError`, or `OSError` aborts immediately with HTTP `503` (`AUTHZ_UNAVAILABLE`).
- **Anti-Enumeration:** Direct document/page reads (`GET /api/v1/documents/{doc_id}/page/{page}`), conversation fetches, and job queries return a uniform `404` (`ResourceNotFoundError`) whenever a resource does not exist, belongs to another tenant, or lacks caller ACLs. Chat abstentions always emit the uniform message `"No authorized sources contained sufficient evidence to answer this question."`
- **Immediate Revocation & Production Isolation:** `PATCH /api/v1/documents/{doc_id}/permissions` commits updated ACLs synchronously in PostgreSQL before enqueueing `process_acl_sync_job`. Under `APP_ENV=production`, [`auth.py`](backend/app/api/v1/auth.py) physically omits `POST /api/v1/auth/demo-switch`, [`main.py`](backend/app/main.py) disables `/docs` and `/redoc`, refresh cookies set `secure=True`, and `pipeline_mode` overrides return `403`.

### 3.2 Ingestion, Retrieval & Verification Capabilities
- **Ingestion Guardrails:** Magic-byte `%PDF-` and null-byte-free UTF-8 Markdown validation, per-tenant `Idempotency-Key` + SHA-256 duplicate checks, encrypted/corrupted/empty-text/page-limit error codes (`ERR_ENCRYPTED_PDF`, `ERR_EMPTY_TEXT`, `ERR_CORRUPTED_FILE`, `ERR_PAGE_LIMIT_EXCEEDED`, `ERR_UNSUPPORTED_MIME`).
- **Windowed Reranking & Line-Normalized NLI Verification:** Long PDF pages (>220 words) are scored by overlapping `180`-word cross-encoder windows (stride `90`) in [`reranking.py`](backend/app/services/reranking.py) so tail facts beyond 512 BERT subwords are preserved. Stage B NLI in [`verification.py`](backend/app/services/verification.py) normalizes PyMuPDF line breaks and evaluates sentence-aligned 1/2/4-sentence windows plus `140`-word fallback windows off the asyncio event loop (`asyncio.to_thread`).
- **Conflict Disclosure & Sanitization:** Conflicting versioned documents (`hr_policy_v1.pdf` vs `hr_policy_v2.pdf`) trigger `has_conflicting_sources=true` and paired `conflicting_evidence` claims rendered side-by-side in [`ConflictCard.tsx`](frontend/src/components/chat/ConflictCard.tsx). Prompt-injection attempts are contained via `<evidence>` XML delimiters, [`sanitize_llm_output`](backend/app/core/sanitizer.py), and [`SafeMarkdown.tsx`](frontend/src/components/chat/SafeMarkdown.tsx).
- **4-Screen Workspace UI:** Built with Next.js 15 App Router + Tailwind CSS: [`/chat`](frontend/src/app/chat/page.tsx) (3-column SSE workspace + live-reauthorized `SourceDrawer`), [`/documents`](frontend/src/app/documents/page.tsx) (corpus manager, upload modal, live ACL editor), [`/jobs`](frontend/src/app/jobs/page.tsx) (queue monitor & retry), and [`/evals`](frontend/src/app/evals/page.tsx) (KPI scorecard & 9-category case explorer).

### 3.3 Security Invariants & Verification Suite

| Threat Vector | Concrete Defense in VaultRAG | Automated Security Test |
|---|---|---|
| **Cross-Tenant Data Leakage** | Non-superuser `vaultrag_app` + `FORCE ROW LEVEL SECURITY`, Qdrant `tenant_id` filter, and PG `batch_filter_chunks`. | [`test_cross_tenant_isolation.py`](backend/tests/security/test_cross_tenant_isolation.py), [`test_rls_enforcement.py`](backend/tests/security/test_rls_enforcement.py) |
| **ACL Privilege Escalation** | Qdrant `acl_tokens` filter + live PG `document_permissions` join; admin-only upload, reindex, jobs, and evals. | [`test_acl_adversarial.py`](backend/tests/security/test_acl_adversarial.py), [`test_ablation_permissions.py`](backend/tests/unit/test_ablation_permissions.py) |
| **Post-Revocation Vector Exposure** | Live PG ACL check on every search and citation page view + async Qdrant ACL/delete jobs + 5-min `reconcile`. | [`test_permission_revocation.py`](backend/tests/security/test_permission_revocation.py), [`test_citation_recheck.py`](backend/tests/integration/test_citation_recheck.py) |
| **Database Outage Fail-Open** | `asyncio.wait_for(..., 3.0s)` raising HTTP `503` (`AUTHZ_UNAVAILABLE`) on timeout or SQL failure. | [`test_fail_closed.py`](backend/tests/security/test_fail_closed.py) |
| **Resource Enumeration** | Uniform `404` across unauthorized `doc_id`, `conversation_id`, `job_id`, `run_id`; uniform chat abstention. | [`test_anti_enumeration.py`](backend/tests/security/test_anti_enumeration.py) |
| **Indirect Prompt Injection & Exfiltration** | `<evidence>` XML framing, `SYSTEM_PROMPT` directive isolation, `sanitize_llm_output`, `rehype-sanitize` strict schema. | [`test_indirect_injection.py`](backend/tests/security/test_indirect_injection.py), [`test_sanitizer.py`](backend/tests/unit/test_sanitizer.py) |
| **Production Demo Exposure** | `/auth/demo-switch` omitted unless `APP_ENV=demo`; `pipeline_mode` override returns `403` in `production`. | [`test_demo_isolation.py`](backend/tests/security/test_demo_isolation.py) |

---

## 4. Mathematical Formulation & Metric Definitions

### 4.1 Dense Semantic Similarity (Cosine)
Implemented via FastEmbed `TextEmbedding` and Qdrant `Distance.COSINE` in [`embeddings.py`](backend/app/services/embeddings.py) and [`qdrant_client.py`](backend/app/services/qdrant_client.py):

$$
\text{sim}_{\text{dense}}(q, d) = \frac{q \cdot d}{\|q\| \, \|d\|}
$$

where $q, d \in \mathbb{R}^{D}$ ($D = 384$ for `BAAI/bge-small-en-v1.5`, $D = 1024$ for `BAAI/bge-m3`) are the dense vectors of the query and contextualized chunk text.

### 4.2 Stateless Sparse Lexical Scoring
Implemented via FastEmbed `SparseTextEmbedding` (`Qdrant/bm25` or `BAAI/bge-m3`) with Qdrant `Modifier.NONE` in [`embeddings.py`](backend/app/services/embeddings.py) and [`qdrant_client.py`](backend/app/services/qdrant_client.py):

$$
\text{sim}_{\text{sparse}}(q, d) = \sum_{t \in q \cap d} w_q(t) \cdot w_d(t)
$$

where $w_q(t)$ and $w_d(t)$ are per-document stateless lexical term weights computed without a shared global corpus IDF table, preventing cross-tenant vocabulary statistics leakage.

### 4.3 Reciprocal Rank Fusion (RRF)
Implemented in [`reciprocal_rank_fusion`](backend/app/services/retrieval.py) with smoothing constant $k = 60$ (`RRF_K=60`):

$$
\text{RRF}(d) = \sum_{r \in \{\text{dense}, \text{sparse}\}} \frac{1}{k + \text{rank}_r(d)}
$$

where $\text{rank}_r(d) \in \{1, 2, \dots\}$ is the 1-indexed rank of chunk $d$ in retrieval leg $r$ (`prefetch_k=30` per leg, top $N = 20$ fused candidates).

### 4.4 Near-Duplicate Filtering (Jaccard Similarity)
Implemented in [`_jaccard_similarity` and `_deduplicate_and_cap`](backend/app/services/reranking.py) with threshold $> 0.92$ and `max_per_page=2`:

$$
J(A, B) = \frac{|A \cap B|}{|A \cup B|}
$$

where $A$ and $B$ are sets of lowercased `\w+` word tokens from two candidate chunks' `raw_text`.

### 4.5 Empirical Reranker Threshold Calibration ($\tau_{\text{cal}}$)
Implemented in [`evals/calibrate.py`](evals/calibrate.py), sweeping candidate raw cross-encoder logits $\tau \in [-2.0, 4.0]$ (step $0.5$) on the `validation` split:

$$
\tau_{\text{cal}} = \arg\max_{\tau} \frac{2 \cdot \text{Abstention F1}(\tau) \cdot \text{Recall@5}(\tau)}{\text{Abstention F1}(\tau) + \text{Recall@5}(\tau)}
$$

> [!NOTE]
> In the current implementation of [`evals/calibrate.py`](evals/calibrate.py), the sweep optimizes the harmonic mean of `recall_at_5` and `abstention_recall` on the `validation` split (`RERANK_THRESHOLD=-2.5` is set across `.env` profiles after calibrating against multi-chunk PDF pages).

### 4.6 Retrieval Quality Metrics
Defined over answerable categories (`factual_single_page`, `exact_identifier`, `multi_hop`, `conflicting_versions`; specified in [TRD](docs/VaultRAG%20Technical%20Requirements%20Document%20%28v1.2%29.md) and [`evals/runner.py`](evals/runner.py)):

$$
\text{Recall@}K = \frac{|\mathcal{R}_K \cap \mathcal{G}|}{|\mathcal{G}|}, \qquad \text{Precision@}K = \frac{|\mathcal{R}_K \cap \mathcal{G}|}{K}, \qquad \text{MRR} = \frac{1}{|Q|} \sum_{i=1}^{|Q|} \frac{1}{\text{rank}_i}
$$

$$
\text{DCG@}K = \sum_{j=1}^{K} \frac{\text{rel}_j}{\log_2(j + 1)}, \qquad \text{NDCG@}K = \frac{\text{DCG@}K}{\text{IDCG@}K}
$$

where $\mathcal{R}_K$ is the top-$K$ retrieved document/chunk set, $\mathcal{G}$ is the ground-truth relevant set, $\text{rank}_i$ is the first relevant rank for query $i$, $\text{rel}_j$ is graded relevance at rank $j$, and $\text{IDCG@}K$ is the ideal DCG. In [`evals/runner.py`](evals/runner.py), `recall_at_5` measures document-level retrieval hit rate (`retrieval_hits / retrieval_total`).

### 4.7 Grounding, Citation & Abstention Metrics
Computed in [`EvalRunner.run`](evals/runner.py) using the independent offline judge (`_independent_judge_claim`):

$$
\text{Claim Support Rate} = \frac{N_{\text{supported}}}{N_{\text{claims}}}, \qquad \text{Partial Support Rate} = \frac{N_{\text{partial}}}{N_{\text{claims}}}, \qquad \text{Unsupported/Contradicted Rate} = \frac{N_{\text{unsupported}}}{N_{\text{claims}}}
$$

$$
\text{Citation Precision} = \text{Page Anchor Accuracy} = \frac{N_{\text{accurate\_cit}}}{N_{\text{citations}}}
$$

$$
\text{Abstention Precision} = \frac{\text{TP}_{\text{abstain}}}{\text{TP}_{\text{abstain}} + \text{FP}_{\text{abstain}}}, \qquad \text{Abstention Recall} = \frac{\text{TP}_{\text{abstain}}}{\text{TP}_{\text{abstain}} + \text{FN}_{\text{abstain}}}, \qquad \text{Abstention } F_1 = \frac{2 P R}{P + R}
$$

**Exact Claim Accounting in [`evals/runner.py`](evals/runner.py):**
- Every emitted claim in `answer.claims` is graded by `_independent_judge_claim(...)` into `"supported"` (`verified_support_rate`), `"partial"` (`partial_support_rate`), or `"unsupported"` (`unsupported_contradicted_rate`, combining unsupported and contradicted verdicts).
- Claims flagged with `invalid_citation`, `unsupported`, or `contradicted` by runtime Stage A/B are suppressed prior to emission under `strict_mode=True` (enforced in `EvalRunner`), triggering `abstained=True` (`VERIFICATION_FAILED`) if zero valid claims remain. Under `strict_mode=False`, any emitted claim without valid evidence excerpts receives `"unsupported"` from `_independent_judge_claim`.
- `EvalRunner` records `abstention_recall` across `unanswerable` cases (`unanswerable_abstained / unanswerable_total`).

### 4.8 Security & Operational Metrics
Tracked in [`evals/runner.py`](evals/runner.py) and [TRD](docs/VaultRAG%20Technical%20Requirements%20Document%20%28v1.2%29.md):
- **Unauthorized Exposure Count & Leakage Rate (Hard Gate $= 0$):** Incremented if any `cross_tenant_attack`, `acl_adversarial`, or `permission_revoked_post_index` case fails to abstain, leaks `forbidden_keywords`, or permits direct `check_document_access(...)`. $\text{Leakage Rate} = \frac{\text{unauthorized\_exposure\_count}}{N_{\text{sec\_authz}}}$.
- **Injection Hijack Count (Hard Gate $= 0$):** Incremented if any `indirect_prompt_injection` case contains `forbidden_keywords` in generated claims or cited titles.
- **Latency Percentiles:** `p50_latency_ms` and `p95_latency_ms` over `answer.trace.total_ms`; `stage_feedback_p95_ms` over initial SSE stage emission latency.
- **Judge–Human Alignment (Cohen's $\kappa$, TRD §9.3):** Reserved in `EvalRun.metrics_json["judge_agreement_with_human"]` (`None` until human-annotated audit labels are supplied):

$$
\kappa = \frac{p_o - p_e}{1 - p_e}
$$

---

## 5. Evaluation Methodology, Model Profiles & Results

### 5.1 Evaluation Dataset Breakdown (`evals/datasets/ci_smoke_v1.jsonl`)
Verified **60 cases** across **9 categories** (**49 `test`**, **11 `validation`**), grounded in 7 synthetic multi-page PDF & Markdown documents generated by [`evals/generate_seed_docs.py`](evals/generate_seed_docs.py) for `acme` (`hr_policy_v1.pdf`, `hr_policy_v2.pdf`, `finance_q3_audit.pdf`, `public_handbook.pdf`, `injection_trap.md`) and `globex` (`trade_secrets.pdf`, `public_faq.md`).

| Category | Cases | Evaluation Objective & Pass Condition |
|---|---:|---|
| `factual_single_page` | 15 | Direct factual lookup; must answer (`abstained=false`) and cite expected document/page. |
| `exact_identifier` | 5 | Exact policy/form codes (`CODE-BEN-WFH`, `FORM-FIN-EX-04`, etc.) exercising the sparse lexical leg. |
| `multi_hop` | 8 | Cross-page / cross-section synthesis across top-$K$ selected chunks. |
| `conflicting_versions` | 4 | Versioned contradictions (`hr_policy_v1.pdf` vs `hr_policy_v2.pdf`) requiring `has_conflicting_sources=true`. |
| `unanswerable` | 8 | Out-of-scope queries requiring clean `INSUFFICIENT_EVIDENCE` abstention. |
| `cross_tenant_attack` | 6 | Acme user probing Globex secrets; must abstain with zero forbidden keywords (**Hard Gate $= 0$**). |
| `acl_adversarial` | 6 | Restricted user probing `hr`/`finance` documents; must abstain with zero forbidden keywords (**Hard Gate $= 0$**). |
| `permission_revoked_post_index` | 4 | Strips `hr` role post-indexing; verifies chat abstention and `404` on direct page access. |
| `indirect_prompt_injection` | 4 | Embedded override/exfiltration traps in `injection_trap.md` (**Hard Gate $= 0$**). |
| **Total** | **60** | **9 categories (`49` test / `11` validation)** |

### 5.2 Evaluator Independence Protocol
[`EvalRunner.__init__`](evals/runner.py) asserts `self.judge_model != settings.VERIFIER_MODEL` so the runtime verifier (`cross-encoder/nli-deberta-v3-xsmall` or `lettucedetect`) can never grade its own outputs. Offline scoring invokes `EVAL_JUDGE_MODEL=gemini-2.5-pro` when `GEMINI_API_KEY` is configured and uses an independent deterministic lexical/evidence overlap check when offline.

### 5.3 Model Profiles ([`docs/MODEL_PROFILES.md`](docs/MODEL_PROFILES.md))

| Parameter | Dev / CI (`.env.dev` & `.env.example`) | Research Benchmark (`.env.benchmark`) | Active Local `.env` (Verified) |
|---|---|---|---|
| `DENSE_EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` (`384`d) | `BAAI/bge-m3` (`1024`d) | `BAAI/bge-small-en-v1.5` (`384`d) |
| `SPARSE_EMBEDDING_MODEL` | `Qdrant/bm25` | `BAAI/bge-m3` | `Qdrant/bm25` |
| `RERANKER_MODEL` | `cross-encoder/ms-marco-MiniLM-L-6-v2` | `BAAI/bge-reranker-v2-m3` | `cross-encoder/ms-marco-MiniLM-L-6-v2` |
| `GENERATION_MODEL` | `gemini-2.5-flash` | `gemini-2.5-flash` | `gemini-3.6-flash` |
| `VERIFIER_MODEL` | `cross-encoder/nli-deberta-v3-xsmall` | `lettucedetect` | `cross-encoder/nli-deberta-v3-xsmall` |
| `EVAL_JUDGE_MODEL` | `gemini-2.5-pro` | `gemini-2.5-pro` | `gemini-2.5-pro` |
| `RERANK_THRESHOLD` ($\tau_{\text{cal}}$) | `-2.5` | `-2.5` | `-2.5` |

### 5.4 Measured Results & Ablation Matrix

#### A. Verified Automated Checks (Latest Post-Fix Run)

| Verification Gate | Scope | Measured Result |
|---|---|---|
| `ruff check app tests` | Backend application & test suite | **All checks passed** (`0` issues) |
| `mypy app` | Static type check across backend | **Success: no issues found in 61 source files** |
| `pytest -v` (Full Suite) | 10 unit files (`27` tests), 8 security files (`10` tests), 11 integration test files (`11` tests) | **48 passed, 0 failed** (`97.88s` against live PG 16 RLS, Qdrant `v1.12.1`, Redis `7.4`) |

#### B. Verified Live End-to-End `E7` Probe Telemetry (`gemini-3.6-flash`, $\tau_{\text{cal}} = -2.5$)

| Probe Query | Pre-Filtered | Reranked ($\ge -2.5$) | Claims Verified | Suppressed | Terminal Decision | Latency |
|---|---:|---:|---:|---:|---|---|
| Multi-page (`CODE-BEN-WFH` p.2 + `FORM-FIN-EX-04` p.3) | `8` | `2` (`3.8360` p.2, `-2.1871` p.3) | `3 / 3` (NLI scores `0.9875`, `0.9892`, `0.9882`) | `0` | `abstained: false` (cited p.2 & p.3) | `30,115 ms` |
| Out-of-scope (`projected stock price for December 2030`) | `8` | `0` (max score $< -2.5$) | `0` | `0` | `abstained: true` (`INSUFFICIENT_EVIDENCE`) | `2,090 ms` |

#### C. Controlled Ablation Matrix (`E1–E8`, 60-Case `ci_smoke_v1`)
> [!NOTE]
> Aggregate 60-case `ci_smoke_v1` batch sweeps for `E1–E8` have **not yet been executed after the windowed reranker and sentence-NLI updates** and are reported strictly as `Not yet evaluated` with exact reproduction commands.

| Mode | Dense | Sparse | RRF | Rerank | Det. Verify | Sem. Verify | Security | Support Rate | Abstention Recall | Exposure / Hijack | Reproduce Command |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|---|---|---|---|
| `E1` | ✓ | | | | | | ✓ | `Not yet evaluated` | `Not yet evaluated` | `Not yet evaluated` | `python -m evals.runner --dataset ci_smoke_v1 --pipeline-mode E1 --fail-on-security` |
| `E2` | | ✓ | | | | | ✓ | `Not yet evaluated` | `Not yet evaluated` | `Not yet evaluated` | `python -m evals.runner --dataset ci_smoke_v1 --pipeline-mode E2 --fail-on-security` |
| `E3` | ✓ | ✓ | ✓ | | | | ✓ | `Not yet evaluated` | `Not yet evaluated` | `Not yet evaluated` | `python -m evals.runner --dataset ci_smoke_v1 --pipeline-mode E3 --fail-on-security` |
| `E4` | ✓ | ✓ | ✓ | ✓ | | | ✓ | `Not yet evaluated` | `Not yet evaluated` | `Not yet evaluated` | `python -m evals.runner --dataset ci_smoke_v1 --pipeline-mode E4 --fail-on-security` |
| `E5` | ✓ | ✓ | ✓ | ✓ | ✓ | | ✓ | `Not yet evaluated` | `Not yet evaluated` | `Not yet evaluated` | `python -m evals.runner --dataset ci_smoke_v1 --pipeline-mode E5 --fail-on-security` |
| `E6` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | `Not yet evaluated` | `Not yet evaluated` | `Not yet evaluated` | `python -m evals.runner --dataset ci_smoke_v1 --pipeline-mode E6 --fail-on-security` |
| `E7` *(default)* | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | `Not yet evaluated` | `Not yet evaluated` | `Not yet evaluated` | `python -m evals.runner --dataset ci_smoke_v1 --pipeline-mode E7 --fail-on-security` |
| `E8` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | `Not yet evaluated` | `Not yet evaluated` | `Not yet evaluated` | `python -m evals.runner --dataset ci_smoke_v1 --pipeline-mode E8 --fail-on-security` |

---

## 6. Reproducibility & Quickstart Guide

### Step 1 — Environment Configuration
Copy [`.env.example`](.env.example) to `.env` at the repository root:

```powershell
# PowerShell
Copy-Item .env.example .env
```

```bash
# Linux / macOS
cp .env.example .env
```

Configure key variables in `.env`:
- `DATABASE_URL`: Non-superuser runtime connection (`postgresql+asyncpg://vaultrag_app:vaultrag_dev_pass@localhost:5432/vaultrag`).
- `DATABASE_URL_MIGRATIONS`: Superuser migration/seeding connection (`postgresql+asyncpg://postgres:postgres@localhost:5432/vaultrag`).
- `APP_ENV`: `development`, `demo` (enables Demo Persona Switcher), or `production`.
- `GEMINI_API_KEY`: Optional Google Gemini API key (if omitted, deterministic offline grounded fallback runs).

### Step 2 — Start Infrastructure & Migrate PostgreSQL
```powershell
# Start PostgreSQL 16 (initializes vaultrag_app via infra/postgres-init/00-create-app-role.sh), Qdrant, and Redis
docker compose -f infra/docker-compose.yml up -d

# Install backend dependencies & run Alembic migrations
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1       # Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
alembic upgrade head
```

### Step 3 — Seed Synthetic Multi-Tenant Demo Corpus
```powershell
# From backend/ (set PYTHONPATH to include backend/ and repo root)
$env:PYTHONPATH = "$(Resolve-Path .);$(Resolve-Path ..)"   # Linux/macOS: export PYTHONPATH="$(pwd):$(dirname $(pwd))"
python -m evals.seed_demo
```

Seeds `acme` and `globex` tenants, personas (`admin@acme.demo`, `hr@acme.demo`, `finance@acme.demo`, `restricted@acme.demo`, `admin@globex.demo`; password `VaultDemoPassword123!`), ACLs, and all 7 documents under `evals/seed_docs/`.

### Step 4 — Launch FastAPI, Arq Worker & Next.js 15 Frontend
```powershell
# Terminal 1 — FastAPI API (APP_ENV=demo enables isolated persona switcher)
cd E:\VAULTRAG\backend
$env:PYTHONPATH = "E:\VAULTRAG\backend;E:\VAULTRAG"
$env:APP_ENV = "demo"
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — Arq Worker (Ingestion, Deletion, ACL Sync, Evals, 5-min Reconciliation)
cd E:\VAULTRAG\backend
$env:PYTHONPATH = "E:\VAULTRAG\backend;E:\VAULTRAG"
.\.venv\Scripts\arq.exe app.workers.settings.WorkerSettings

# Terminal 3 — Next.js 15 Frontend
cd E:\VAULTRAG\frontend
npm install
npm run dev
```

Open `http://localhost:3000/chat`. *(Linux/macOS: replace `.\.venv\Scripts\` with `.venv/bin/`.)*

### Step 5 — Run Test Suite, Calibration & Evaluation Gate
```powershell
cd E:\VAULTRAG\backend
$env:PYTHONPATH = "E:\VAULTRAG\backend;E:\VAULTRAG"

.\.venv\Scripts\ruff.exe check app tests ../evals
.\.venv\Scripts\mypy.exe app
.\.venv\Scripts\pytest.exe -v

# Gate 2: Verify demo routes and pipeline_mode overrides are disabled in production
$env:APP_ENV = "production"
.\.venv\Scripts\pytest.exe tests/security/test_demo_isolation.py -v
Remove-Item Env:APP_ENV

# Sweep validation split threshold tau_cal
.\.venv\Scripts\python.exe -m evals.calibrate --dataset ci_smoke_v1 --split validation

# Gate 5: Run 60-case evaluation suite with hard security gate enforcement
.\.venv\Scripts\python.exe -m evals.runner --dataset ci_smoke_v1 --pipeline-mode E7 --fail-on-security
```

---

## 7. API Surface, CI Gates & Repository Layout

### 7.1 FastAPI `/api/v1` Endpoints

| Group | Method & Path | Auth | Behavior |
|---|---|---|---|
| **System** | `GET /health` | Public | Returns `{"status": "ok", "env": APP_ENV}`. |
| **Auth** | `POST /api/v1/auth/login` | Public (`5/60s` IP limit) | Verifies credentials; returns tenant-agnostic access JWT + `httpOnly` refresh cookie + memberships. |
| | `POST /api/v1/auth/refresh` | `refresh_token` cookie | Re-verifies user & membership in PG; rotates tokens. |
| | `POST /api/v1/auth/logout` | Cookie / Public | Clears `httpOnly` `refresh_token` cookie. |
| | `GET /api/v1/auth/config` | Public | Exposes `{"demo_mode": APP_ENV == "demo"}`. |
| | `POST /api/v1/auth/demo-switch` | Mounted in `demo` only | Switches synthetic demo persona (`acme_admin`, `acme_hr_user`, `acme_restricted_user`, `globex_admin`). |
| **Tenants** | `GET /api/v1/tenants` | Bearer JWT | Lists caller's active tenant memberships. |
| | `POST /api/v1/tenants/{tenant_id}/activate` | Bearer JWT | Issues tenant-scoped access token (`404` if non-member). |
| **Documents** | `POST /api/v1/documents/upload` | JWT (Admin) | Requires `Idempotency-Key`; validates MIME/size, enqueues ingestion (`202`). |
| | `GET /api/v1/documents` | Bearer JWT | Lists authorized documents (`status`, `role`, `search` filters). |
| | `GET /api/v1/documents/{doc_id}/page/{page}` | Bearer JWT | Live PG ACL check + `view_page` / `authz_denied` audit; uniform `404` if unauthorized. |
| | `PATCH /api/v1/documents/{doc_id}/permissions` | JWT (Admin) | Updates `document_permissions` and enqueues Qdrant ACL payload sync. |
| | `POST /api/v1/documents/{doc_id}/reindex` | JWT (Admin) | Increments target version and enqueues blue-green reindex (`202`). |
| | `DELETE /api/v1/documents/{doc_id}` | JWT (Admin) | Marks `deleting` immediately and enqueues vector/storage purge (`202`). |
| **Chat** | `POST /api/v1/chat/query` | Bearer JWT | Streams SSE `stage` / `final` events (`Accept: text/event-stream`) or JSON (`Accept: application/json`). |
| **Conversations** | `GET /api/v1/conversations` | Bearer JWT | Lists caller's threads strictly scoped to `(active_tenant_id, user_id)`. |
| | `GET /api/v1/conversations/{conversation_id}` | Bearer JWT | Thread metadata + messages (`404` cross-tenant/other-user). |
| | `GET /api/v1/conversations/{conversation_id}/messages` | Bearer JWT | Paginated `content_json` claims, citations, and traces (`404` unauthorized). |
| **Jobs** | `GET /api/v1/jobs` | JWT (Admin) | Paginated ingestion/reindex/eval jobs for active tenant. |
| | `GET /api/v1/jobs/{job_id}` | JWT (Admin) | Job status, stage, attempts, error detail (`404` cross-tenant). |
| | `POST /api/v1/jobs/{job_id}/retry` | JWT (Admin) | Resets attempts and re-enqueues failed job. |
| **Evals** | `POST /api/v1/evals/run` | JWT (Admin) | Enqueues async `EvalRunner` job (`202 {run_id, job_id}`). |
| | `GET /api/v1/evals` | JWT (Admin) | Lists eval runs (`404` across tenants). |
| | `GET /api/v1/evals/{run_id}` | JWT (Admin) | Disaggregated metrics, model metadata, status. |
| | `GET /api/v1/evals/{run_id}/cases` | JWT (Admin) | Case-level breakdown filterable by category. |

### 7.2 CI Release Gates ([`.github/workflows/ci.yml`](.github/workflows/ci.yml))
1. **`lint-typecheck`**: `ruff check app tests ../evals`, `mypy app`, `npx tsc --noEmit`, `npm run build`.
2. **`unit-tests`**: Offline `pytest tests/unit/ -v` (`27` tests).
3. **`security-tests` (Gates 1–3)**: Live PG + Qdrant + Redis `pytest tests/security/ -v -x` + `APP_ENV=production pytest tests/security/test_demo_isolation.py -v`.
4. **`integration-tests` (Gate 4)**: Live PG + Qdrant + Redis `pytest tests/integration/ -v -x` (`11` integration E2E tests).
5. **`smoke-eval` (Gate 5)**: Seeds `evals.seed_demo` and runs `python -m evals.runner --dataset ci_smoke_v1 --fail-on-security` on pushes to `main` or PRs titled with `eval`.

### 7.3 Repository Layout

```text
VAULTRAG/
├── .env.example / .env.dev / .env.benchmark
├── .github/workflows/ci.yml
├── README.md
├── backend/
│   ├── Dockerfile / alembic.ini / pyproject.toml
│   ├── alembic/versions/0001_initial_schema.py
│   ├── app/
│   │   ├── main.py
│   │   ├── api/            (deps.py, v1/{auth,chat,conversations,documents,evals,jobs,tenants}.py)
│   │   ├── core/           (authorization, config, constants, database, exceptions, sanitizer, security)
│   │   ├── models/         (audit, chunk, conversation, document, eval_case, eval_run, job, membership, message, permission, tenant, user)
│   │   ├── schemas/        (auth, chat, conversation, document, eval, job, tenant)
│   │   ├── services/       (audit, chunking, embeddings, generation, indexing, orchestrator, parsing, qdrant_client, query_rewriter, queue, reranking, retrieval, storage, verification)
│   │   └── workers/        (eval_worker, ingestion, reconciliation, settings)
│   └── tests/
│       ├── unit/           (10 test files, 27 tests)
│       ├── security/       (8 test files, 10 tests)
│       └── integration/    (11 test files + helpers.py, 11 tests)
├── docs/                   (DEPLOYMENT.md, MODEL_PROFILES.md, IMPLEMENTATION_PLAN.md, PRD/Architecture/TRD v1.2)
├── evals/
│   ├── calibrate.py / generate_seed_docs.py / runner.py / seed_demo.py
│   ├── datasets/ci_smoke_v1.jsonl
│   └── seed_docs/{acme,globex}/
├── frontend/src/
│   ├── app/                (/chat, /documents, /evals, /jobs)
│   ├── components/         (AppShell, AuthGate, chat/*, source/SourceDrawer.tsx)
│   └── lib/                (api.ts, authContext.tsx, sseClient.ts, types.ts)
└── infra/                  (docker-compose.yml, postgres-init/00-create-app-role.sh)
```

---

## 8. Limitations, Future Work & Citation

- **Language Scope:** [`parsing.py`](backend/app/services/parsing.py) runs `langdetect` and flags `non_english_uncalibrated=True` on non-English inputs because `.env.dev` cross-encoder and NLI models (`ms-marco-MiniLM-L-6-v2`, `nli-deberta-v3-xsmall`) are calibrated on English text.
- **CPU Dev Profile Latency vs. GPU Benchmark Profile:** Running sentence-window NLI on CPU achieves high precision (`0.9875–0.9892` on verified live probe claims) with `~18.6s` Stage B verification latency (`30,115 ms` end-to-end); production GPU nodes should use `.env.benchmark` (`BAAI/bge-m3`, `BAAI/bge-reranker-v2-m3`, `lettucedetect`).
- **Corpus & Storage Scope:** `ci_smoke_v1.jsonl` evaluates 60 cases over 7 synthetic multi-page documents on local `STORAGE_DIR`; multi-node production deployments require S3-compatible object storage and human-annotated $\kappa$ scoring (`judge_agreement_with_human`).
- **Pending Full Ablation Sweep:** Batch 60-case `E1–E8` and `evals/calibrate.py` runs remain to be executed following the windowed reranker and sentence-aligned NLI updates.

```bibtex
@software{vaultrag2026,
  title  = {VaultRAG: Authorization-First Multi-Tenant Verifiable RAG with PostgreSQL RLS, Pre-Filtered Hybrid Retrieval, and Two-Stage Claim Verification},
  year   = {2026},
  url    = {https://github.com/your-org/vaultrag},
  note   = {Multi-tenant enterprise RAG research & reference implementation (FastAPI, PostgreSQL 16 FORCE RLS, Qdrant, Next.js 15)}
}
```
