from __future__ import annotations

import math


def recall_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    """Recall@k：前 k 个结果中命中的相关项占全部相关项比例。"""
    if not relevant:
        return 0.0
    return len(set(ranked[:k]) & relevant) / len(relevant)


def mrr(ranked: list[str], relevant: set[str]) -> float:
    """MRR：第一个相关结果的倒数排名；无相关结果返回 0。"""
    for i, x in enumerate(ranked, start=1):
        if x in relevant:
            return 1.0 / i
    return 0.0


def ndcg_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    """nDCG@k：按排名加权命中，除以理想排序。"""
    if not relevant:
        return 0.0
    dcg = sum(
        1.0 / math.log2(i + 2)
        for i, x in enumerate(ranked[:k])
        if x in relevant
    )
    idcg = sum(1.0 / math.log2(i + 2) for i in range(min(len(relevant), k)))
    return dcg / idcg if idcg > 0 else 0.0


def summarize(values: list[float]) -> dict:
    if not values:
        return {"count": 0, "mean": 0.0, "p50": 0.0, "p90": 0.0}
    vals = sorted(values)
    n = len(vals)

    def pct(p: float) -> float:
        return vals[min(n - 1, int(p * n))]

    return {
        "count": n,
        "mean": sum(vals) / n,
        "p50": pct(0.5),
        "p90": pct(0.9),
    }
