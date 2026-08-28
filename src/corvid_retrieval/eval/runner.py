from __future__ import annotations

import json
from pathlib import Path

from ..db import connect
from ..embed import get_provider
from ..config import get_settings
from ..retrieval.keyword import keyword_branch, paradedb_enabled, pick_search_configs
from ..retrieval.rerank import get_reranker
from ..retrieval.rrf import fuse
from ..retrieval.vector import dense_branch, sparse_branch
from ..service import _fetch_documents, DEFAULT_WEIGHTS
from .metrics import mrr, ndcg_at_k, recall_at_k, summarize


def load_evalset(path: str | Path) -> list[dict]:
    """JSONL 评测集：每行 {"query", "expected": [asset_key...], "types"?: [...]}"""
    cases = []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        case = json.loads(line)
        assert case["query"] and case["expected"], f"非法评测条目: {line}"
        cases.append(case)
    return cases


def _id_key_map(conn, ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = conn.execute(
        "SELECT id, asset_key FROM semantic_assets WHERE id = ANY(%s::bigint[])",
        (list(set(ids)),),
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def _ordered_keys(id_list: list[int], id_key: dict[int, str]) -> list[str]:
    return [id_key[i] for i in id_list if i in id_key]


def run_case(
    conn,
    case: dict,
    *,
    methods: tuple[str, ...],
    top_k: int,
    branch_top_k: int,
    weights: dict[str, float] | None,
    provider,
) -> dict[str, list[str]]:
    query = case["query"]
    types = case.get("types")
    emb = provider.embed([query])[0]
    configs = pick_search_configs(conn, query)
    weights = {**DEFAULT_WEIGHTS, **(weights or {})}

    kw_ids = keyword_branch(
        conn,
        query,
        configs,
        types=types,
        top_k=branch_top_k,
        use_bm25=get_settings().use_paradedb and paradedb_enabled(conn),
    )
    dn_ids = dense_branch(conn, emb.dense, types=types, top_k=branch_top_k)
    sp_ids = sparse_branch(conn, emb.sparse, types=types, top_k=branch_top_k)
    fused = fuse(
        [
            (kw_ids, weights.get("keyword", 1.0)),
            (dn_ids, weights.get("dense", 1.0)),
            (sp_ids, weights.get("sparse", 0.7)),
        ]
    )

    id_key = _id_key_map(conn, [*kw_ids, *dn_ids, *sp_ids, *[i for i, _ in fused]])

    ordered: dict[str, list[str]] = {}
    if "keyword" in methods:
        ordered["keyword"] = _ordered_keys(kw_ids[:top_k], id_key)
    if "dense" in methods:
        ordered["dense"] = _ordered_keys(dn_ids[:top_k], id_key)
    if "sparse" in methods:
        ordered["sparse"] = _ordered_keys(sp_ids[:top_k], id_key)
    if "hybrid_rrf" in methods:
        ordered["hybrid_rrf"] = _ordered_keys([i for i, _ in fused][:top_k], id_key)
    if "hybrid_rerank" in methods:
        candidates = [i for i, _ in fused][: max(branch_top_k, top_k * 4)]
        docs = _fetch_documents(conn, candidates)
        documents = []
        for doc_id, score in fused:
            if doc_id not in docs:
                continue
            d = docs[doc_id]
            d["score_rrf"] = score
            documents.append(d)
        reranked = get_reranker().rerank(query, documents)[:top_k]
        ordered["hybrid_rerank"] = [d["asset_key"] for d, _ in reranked]

    return ordered


def run(
    cases: list[dict],
    *,
    methods: tuple[str, ...] = (
        "keyword",
        "dense",
        "sparse",
        "hybrid_rrf",
        "hybrid_rerank",
    ),
    top_k: int = 5,
    branch_top_k: int = 20,
    weights: dict[str, float] | None = None,
    conn=None,
) -> dict:
    conn = conn or connect()
    provider = get_provider()
    weights = {**DEFAULT_WEIGHTS, **(weights or {})}

    per_method: dict[str, list[dict]] = {m: [] for m in methods}
    for case in cases:
        ordered = run_case(
            conn,
            case,
            methods=methods,
            top_k=top_k,
            branch_top_k=branch_top_k,
            weights=weights,
            provider=provider,
        )
        relevant = set(case["expected"])
        for m in methods:
            ranked = ordered[m]
            per_method[m].append(
                {
                    "query": case["query"],
                    "recall": recall_at_k(ranked, relevant, top_k),
                    "mrr": mrr(ranked, relevant),
                    "ndcg": ndcg_at_k(ranked, relevant, top_k),
                }
            )

    report: dict = {"top_k": top_k, "methods": {}}
    for m in methods:
        vals = per_method[m]
        report["methods"][m] = {
            "recall": summarize([v["recall"] for v in vals]),
            "mrr": summarize([v["mrr"] for v in vals]),
            "ndcg": summarize([v["ndcg"] for v in vals]),
            "zero_recall": [v["query"] for v in vals if v["recall"] == 0.0],
        }
    return report
