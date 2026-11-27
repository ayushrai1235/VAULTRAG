from app.core.config import get_settings


def test_default_dev_settings() -> None:
    settings = get_settings()
    assert settings.DENSE_EMBEDDING_MODEL == "BAAI/bge-small-en-v1.5"
    assert settings.DENSE_EMBEDDING_DIM == 384
    assert settings.SPARSE_EMBEDDING_MODEL == "Qdrant/bm25"
    assert settings.RERANKER_MODEL == "cross-encoder/ms-marco-MiniLM-L-6-v2"
    assert settings.VERIFIER_MODEL == "cross-encoder/nli-deberta-v3-xsmall"
    assert settings.EVAL_JUDGE_MODEL != settings.VERIFIER_MODEL
    assert settings.MAX_UPLOAD_SIZE_MB == 25
    assert settings.MAX_PAGES == 200
    assert settings.RRF_K == 60
    assert "vaultrag_app" in settings.DATABASE_URL
