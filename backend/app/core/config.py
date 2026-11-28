from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=("../.env.dev", ".env.dev", "../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: Literal["development", "demo", "production"] = "development"
    FRONTEND_URL: str = "http://localhost:3000"

    # --- Database ---
    DATABASE_URL: str = (
        "postgresql+asyncpg://vaultrag_app:vaultrag_dev_pass@localhost:5432/vaultrag"
    )
    DATABASE_URL_MIGRATIONS: str | None = None
    VAULTRAG_APP_PASSWORD: str = "vaultrag_dev_pass"
    DB_AUTHZ_TIMEOUT_SECONDS: float = 3.0

    # --- Infrastructure ---
    REDIS_URL: str = "redis://localhost:6379/0"
    QDRANT_URL: str = "http://localhost:6333"
    QDRANT_COLLECTION: str = "knowledge_chunks"
    STORAGE_DIR: str = "./storage"
    GEMINI_API_KEY: str | None = None

    # --- Auth ---
    JWT_SECRET_KEY: str = "dev-only-insecure-secret-do-not-use-in-prod-32chars"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_EXPIRE_MINUTES: int = 60
    JWT_REFRESH_EXPIRE_DAYS: int = 7

    # --- Model Profiles ---
    DENSE_EMBEDDING_MODEL: str = "BAAI/bge-small-en-v1.5"
    DENSE_EMBEDDING_DIM: int = 384
    SPARSE_EMBEDDING_MODEL: str = "Qdrant/bm25"
    RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    GENERATION_MODEL: str = "gemini-2.5-flash"
    VERIFIER_MODEL: str = "cross-encoder/nli-deberta-v3-xsmall"

    # --- Pipeline ---
    CHUNK_SIZE_TOKENS: int = 500
    CHUNK_OVERLAP_TOKENS: int = 60
    MAX_UPLOAD_SIZE_MB: int = 25
    MAX_PAGES: int = 200
    RRF_K: int = 60
    RERANK_TOP_N: int = 20
    GENERATION_TOP_K: int = 6
    RERANK_THRESHOLD: float = -2.5

    # --- Ablation / Experimental ---
    PIPELINE_MODE: str = "E7"

    # --- Evaluation ---
    EVAL_JUDGE_MODEL: str = "gemini-2.5-pro"


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
