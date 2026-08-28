from __future__ import annotations

from abc import ABC, abstractmethod

from ..config import get_settings


class Reranker(ABC):
    @abstractmethod
    def rerank(self, query: str, documents: list[dict]) -> list[tuple[dict, float]]:
        ...


class NoneReranker(Reranker):
    """默认：不精排，按传入顺序返回，score 取 rrf 分。"""

    def rerank(self, query: str, documents: list[dict]) -> list[tuple[dict, float]]:
        return [(d, d["score_rrf"]) for d in documents]


class BGEReranker(Reranker):
    def __init__(self, model: str | None = None) -> None:
        from FlagEmbedding import FlagReranker

        self._model = FlagReranker(model or get_settings().reranker_model)

    def rerank(self, query: str, documents: list[dict]) -> list[tuple[dict, float]]:
        if not documents:
            return []
        pairs = [[query, d["title"] + "\n" + d["body"]] for d in documents]
        scores = self._model.compute_score(pairs, normalize=True)
        if not isinstance(scores, list):
            scores = [scores]
        ranked = sorted(zip(documents, scores), key=lambda x: x[1], reverse=True)
        return ranked


def get_reranker() -> Reranker:
    backend = get_settings().reranker_backend
    if backend == "bge-reranker":
        return BGEReranker()
    return NoneReranker()
