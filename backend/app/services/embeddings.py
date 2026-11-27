import asyncio
from typing import Any

from fastembed import SparseTextEmbedding, TextEmbedding
from qdrant_client.models import SparseVector

from app.core.config import get_settings


class EmbeddingService:
    """Process-scoped lazy-loaded dense and stateless sparse embedding service.

    Loaded on demand in FastAPI (query encoding) and Arq worker (chunk encoding).
    Does not load reranker or verifier weights.
    """

    _dense_model: Any = None
    _sparse_model: Any = None

    @classmethod
    def _get_dense_model(cls) -> Any:
        if cls._dense_model is None:
            settings = get_settings()
            cls._dense_model = TextEmbedding(model_name=settings.DENSE_EMBEDDING_MODEL)
        return cls._dense_model

    @classmethod
    def _get_sparse_model(cls) -> Any:
        if cls._sparse_model is None:
            settings = get_settings()
            cls._sparse_model = SparseTextEmbedding(
                model_name=settings.SPARSE_EMBEDDING_MODEL
            )
        return cls._sparse_model

    @classmethod
    def _encode_dense_sync(cls, texts: list[str]) -> list[list[float]]:
        model = cls._get_dense_model()
        return [vec.tolist() for vec in model.embed(texts)]

    @classmethod
    def _encode_sparse_sync(cls, texts: list[str]) -> list[SparseVector]:
        model = cls._get_sparse_model()
        vectors: list[SparseVector] = []
        for item in model.embed(texts):
            vectors.append(
                SparseVector(
                    indices=[int(i) for i in item.indices.tolist()],
                    values=[float(v) for v in item.values.tolist()],
                )
            )
        return vectors

    async def embed_dense(self, texts: list[str]) -> list[list[float]]:
        """Batch dense embedding executed off the asyncio event loop."""
        if not texts:
            return []
        return await asyncio.to_thread(self._encode_dense_sync, texts)

    async def embed_sparse(self, texts: list[str]) -> list[SparseVector]:
        """Stateless per-document sparse encoding executed off the asyncio event loop."""
        if not texts:
            return []
        return await asyncio.to_thread(self._encode_sparse_sync, texts)

    async def embed_query_dense(self, query: str) -> list[float]:
        """Embed a single search query into a dense vector."""
        return (await self.embed_dense([query]))[0]

    async def embed_query_sparse(self, query: str) -> SparseVector:
        """Embed a single search query into a sparse vector."""
        return (await self.embed_sparse([query]))[0]
