from __future__ import annotations

import time

from psycopg.types.json import Jsonb

from .config import get_settings
from .db import connect
from .embed import get_provider
from .retrieval.keyword import keyword_branch, paradedb_enabled, pick_search_configs
from .retrieval.rerank import get_reranker
from .retrieval.rrf import fuse
from .retrieval.vector import dense_branch, sparse_branch

DEFAULT_WEIGHTS = {"keyword": 1.0, "dense": 1.0, "sparse": 0.7}


def _fetch_documents(conn, ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    rows = conn.execute(
        """
        SELECT id, asset_type, asset_key, title, body, payload, source, tags
        FROM semantic_assets WHERE id = ANY(%s::bigint[])
        """,
        (ids,),
    ).fetchall()
    return {
        r[0]: {
            "id": r[0],
            "asset_type": r[1],
            "asset_key": r[2],
            "title": r[3],
            "body": r[4],
            "payload": r[5],
            "source": r[6],
            "tags": r[7],
        }
        for r in rows
    }


def search(
    query: str,
    *,
    tenant: str = "default",
    types: list[str] | None = None,
    weights: dict[str, float] | None = None,
    k: int | None = None,
    branch_top_k: int | None = None,
    final_top_k: int | None = None,
    rerank: bool = True,
    conn=None,
) -> dict:
    s = get_settings()
    conn = conn or connect()
    weights = {**DEFAULT_WEIGHTS, **(weights or {})}
    k = k or s.rrf_k
    branch_top_k = branch_top_k or s.branch_top_k
    final_top_k = final_top_k or s.final_top_k

    t0 = time.perf_counter()

    degraded: list[str] = []

    # 向量化失败（模型/API 故障）时降级为关键词路，不抛 500
    try:
        provider = get_provider()
        emb = provider.embed([query])[0]
        dense_ok, sparse_ok = True, True
    except Exception:
        emb, dense_ok, sparse_ok = None, False, False
        degraded.append("embedding")

    configs = pick_search_configs(conn, query)
    use_bm25 = s.use_paradedb and paradedb_enabled(conn)
    kw_ids = keyword_branch(
        conn, query, configs, tenant=tenant, types=types, top_k=branch_top_k, use_bm25=use_bm25
    )
    dn_ids = (
        dense_branch(conn, emb.dense, tenant=tenant, types=types, top_k=branch_top_k)
        if dense_ok and emb is not None
        else []
    )
    sp_ids = (
        sparse_branch(conn, emb.sparse, tenant=tenant, types=types, top_k=branch_top_k)
        if sparse_ok and emb is not None
        else []
    )

    branches = [(kw_ids, weights.get("keyword", 1.0))]
    if dense_ok:
        branches.append((dn_ids, weights.get("dense", 1.0)))
    if sparse_ok:
        branches.append((sp_ids, weights.get("sparse", 0.7)))
    fused = fuse(branches, k=k)

    candidates = fused[: max(branch_top_k, final_top_k * 4)]
    docs = _fetch_documents(conn, [i for i, _ in candidates])
    documents = []
    for doc_id, score in candidates:
        if doc_id not in docs:
            continue
        doc = docs[doc_id]
        doc["score_rrf"] = score
        documents.append(doc)

    # 精排失败（模型/API 故障）时降级为 RRF 排序，不抛 500
    if rerank and documents:
        try:
            reranker = get_reranker()
            ranked = reranker.rerank(query, documents)[:final_top_k]
        except Exception:
            degraded.append("rerank")
            ranked = [(d, d["score_rrf"]) for d in documents[:final_top_k]]
    else:
        ranked = [(d, d["score_rrf"]) for d in documents[:final_top_k]]

    hits = []
    for doc, score in ranked:
        hit = dict(doc)
        hit["score"] = score
        hits.append(hit)

    latency_ms = int((time.perf_counter() - t0) * 1000)
    _log(conn, query, tenant, hits, latency_ms)

    return {
        "query": query,
        "config": configs,
        "keyword_engine": "paradedb_bm25" if use_bm25 else "tsvector",
        "asset_type_filter": types,
        "branch_sizes": {"keyword": len(kw_ids), "dense": len(dn_ids), "sparse": len(sp_ids)},
        "degraded": degraded,
        "hits": hits,
        "latency_ms": latency_ms,
    }


def _log(conn, query: str, tenant: str, hits: list[dict], latency_ms: int) -> None:
    try:
        conn.execute(
            """
            INSERT INTO search_query_log
                (tenant_id, query, assets_returned, top_hit_id, latency_ms)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                tenant,
                query,
                Jsonb([h["id"] for h in hits]),
                hits[0]["id"] if hits else None,
                latency_ms,
            ),
        )
    except Exception:
        pass
