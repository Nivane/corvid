from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np
from pgvector import SparseVector

from .config import get_settings


@dataclass
class Embedding:
    dense: np.ndarray
    sparse: dict[int, float] | None = None


class EmbeddingProvider(ABC):
    @abstractmethod
    def embed(self, texts: list[str]) -> list[Embedding]:
        ...


class RandomProvider(EmbeddingProvider):
    """Smoke-test 用：确定性伪随机向量，保证 pipeline 可跑通。"""

    def __init__(self, dim: int = 1024) -> None:
        self._dim = dim
        self._sparse_dim = get_settings().sparse_dim
        self._rng = np.random.default_rng(42)

    def embed(self, texts: list[str]) -> list[Embedding]:
        out = []
        for text in texts:
            seed = abs(hash(text)) % (2**32)
            rng = np.random.default_rng(seed)
            vec = rng.normal(size=self._dim)
            vec /= np.linalg.norm(vec)
            nonzeros = {
                int(i): float(v)
                for i, v in zip(rng.choice(self._sparse_dim, size=16, replace=False), rng.normal(size=16))
            }
            out.append(Embedding(dense=vec, sparse=nonzeros))
        return out


class BGEM3Provider(EmbeddingProvider):
    def __init__(self, model: str | None = None) -> None:
        from FlagEmbedding import BGEM3FlagModel

        self._model = BGEM3FlagModel(model or get_settings().embedding_model)

    def embed(self, texts: list[str]) -> list[Embedding]:
        out = self._model.encode(
            texts,
            return_dense=True,
            return_sparse=True,
        )
        dense_vecs = np.asarray(out["dense_vecs"], dtype=np.float32)
        lexicals = out["lexical_weights"]
        results = []
        for i in range(len(texts)):
            weights = sorted(
                ((int(k), float(v)) for k, v in lexicals[i].items()),
                key=lambda kv: kv[1],
                reverse=True,
            )[:1000]
            results.append(Embedding(dense=dense_vecs[i], sparse=dict(weights)))
        return results


class OpenAICompatProvider(EmbeddingProvider):
    """仅 dense；sparse 路留空（由关键词路兜底）。"""

    def __init__(self) -> None:
        from openai import OpenAI

        s = get_settings()
        kwargs: dict = {}
        if s.openai_base_url:
            kwargs["base_url"] = s.openai_base_url
        if s.openai_api_key:
            kwargs["api_key"] = s.openai_api_key
        self._client = OpenAI(**kwargs)
        self._model = s.openai_embedding_model

    def embed(self, texts: list[str]) -> list[Embedding]:
        resp = self._client.embeddings.create(model=self._model, input=texts)
        return [
            Embedding(dense=np.asarray(d.embedding, dtype=np.float32))
            for d in resp.data
        ]


def get_provider() -> EmbeddingProvider:
    backend = get_settings().embedding_backend
    if backend == "bge-m3":
        return BGEM3Provider()
    if backend == "openai":
        return OpenAICompatProvider()
    return RandomProvider(get_settings().embedding_dim)


def sparse_to_db(sparse: dict[int, float] | None, dim: int | None = None) -> SparseVector | None:
    if not sparse:
        return None
    dim = dim or get_settings().sparse_dim
    return SparseVector(sparse, dim)
