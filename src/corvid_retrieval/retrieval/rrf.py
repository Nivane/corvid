from __future__ import annotations

from collections import defaultdict


def fuse(
    branches: list[tuple[list[int], float]],
    k: int = 60,
) -> list[tuple[int, float]]:
    """Reciprocal Rank Fusion：sum(weight / (k + rank))，rank 从 1 起。

    branches: [(ordered_ids, weight), ...]，每个分支 id 已按各自分数从优到劣排序。
    返回按融合分降序的 [(id, score)]。纯函数，可单测。
    """
    scores: dict[int, float] = defaultdict(float)
    for ordered_ids, weight in branches:
        for rank, doc_id in enumerate(ordered_ids, start=1):
            scores[doc_id] += weight / (k + rank)
    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
