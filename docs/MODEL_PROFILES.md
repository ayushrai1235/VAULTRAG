# VaultRAG Model Profiles & Calibration Guide

VaultRAG separates lightweight CPU-friendly development/CI defaults from GPU-backed research benchmark profiles.

## 1. Profile Comparison

| Parameter | Dev / CI (`.env.dev`) | Research Benchmark (`.env.benchmark`) | Notes |
|---|---|---|---|
| `DENSE_EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | `BAAI/bge-m3` | Must match `DENSE_EMBEDDING_DIM` & Qdrant collection dimension |
| `DENSE_EMBEDDING_DIM` | `384` | `1024` | Recreate Qdrant collection if switching dimension |
| `SPARSE_EMBEDDING_MODEL` | `Qdrant/bm25` | `BAAI/bge-m3` | Stateless per-document weighting prevents cross-tenant IDF leakage |
| `RERANKER_MODEL` | `cross-encoder/ms-marco-MiniLM-L-6-v2` | `BAAI/bge-reranker-v2-m3` | Executed off event loop via `asyncio.to_thread` |
| `VERIFIER_MODEL` | `cross-encoder/nli-deberta-v3-xsmall` | `lettucedetect` | Runtime claim support verifier |
| `EVAL_JUDGE_MODEL` | `gemini-2.5-pro` | `gemini-2.5-pro` | Independent offline judge (**must differ from `VERIFIER_MODEL`**) |

## 2. Process-Scoped Lazy Loading

- Models are loaded strictly on first use inside each process.
- The Arq worker loads `EmbeddingService` only (never reranker or verifier weights).
- The FastAPI server loads `EmbeddingService`, `RerankingService`, and `SemanticVerifier` lazily on query requests.

## 3. Threshold Calibration (`τ_cal`)

Never hardcode an uncalibrated probability cutoff. Sweep `τ` strictly on the validation split (`evals/calibrate.py`) to maximize the harmonic mean of `Abstention F1` and `Recall@5`, then set `RERANK_THRESHOLD` in your `.env` profile.
