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


class RerankerAPIProvider(Reranker):
    """API 化精排（Cohere 兼容 rerank 接口，覆盖 Cohere / SiliconFlow 等）。

    POST {url} {"model","query","documents":[{"id","text"}],"top_n"}
    返回 {"results":[{"index","relevance_score","document"}]}
    """

    def __init__(self) -> None:
        import httpx

        s = get_settings()
        self._client = httpx.Client(
            base_url=s.rerank_api_url,
            headers={"Authorization": f"Bearer {s.rerank_api_key}"},
            timeout=30.0,
        )
        self._model = s.rerank_api_model

    def rerank(self, query: str, documents: list[dict]) -> list[tuple[dict, float]]:
        if not documents:
            return []
        payload = {
            "model": self._model,
            "query": query,
            "documents": [
                {"id": str(d["id"]), "text": d["title"] + "\n" + d["body"]}
                for d in documents
            ],
            "top_n": len(documents),
        }
        resp = self._client.post("/rerank", json=payload)
        resp.raise_for_status()
        results = resp.json()["results"]
        index2doc = {i: d for i, d in enumerate(documents)}
        ranked = [
            (index2doc[r["index"]], float(r["relevance_score"]))
            for r in sorted(results, key=lambda x: x["relevance_score"], reverse=True)
        ]
        return ranked


def get_reranker() -> Reranker:
    backend = get_settings().reranker_backend
    if backend == "bge-reranker":
        return BGEReranker()
    if backend == "api":
        return RerankerAPIProvider()
    return NoneReranker()
