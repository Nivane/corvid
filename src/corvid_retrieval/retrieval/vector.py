from __future__ import annotations

import numpy as np
from pgvector import SparseVector

from ..config import get_settings


def dense_branch(
    conn,
    dense: np.ndarray,
    *,
    tenant: str = "default",
    types: list[str] | None = None,
    top_k: int = 20,
    status: str = "active",
) -> list[int]:
    """dense ANN（HNSW cosine）路。"""
    sql = f"""
        SELECT id
        FROM semantic_assets
        WHERE tenant_id = %s AND status = %s
        {_type_filter(types)}
        ORDER BY dense_embedding <=> %s, id
        LIMIT %s
    """
    params: list = [tenant, status]
    if types:
        params.append(types)
    params.extend([dense, top_k])
    rows = conn.execute(sql, params).fetchall()
    return [r[0] for r in rows]


def sparse_branch(
    conn,
    sparse: dict[int, float] | None,
    *,
    tenant: str = "default",
    types: list[str] | None = None,
    top_k: int = 20,
    status: str = "active",
) -> list[int]:
    """sparse ANN（bge-m3 lexical，sparsevec_cosine_ops）路。"""
    if not sparse:
        return []
    sv = SparseVector(sparse, get_settings().sparse_dim)
    sql = f"""
        SELECT id
        FROM semantic_assets
        WHERE tenant_id = %s AND status = %s
        {_type_filter(types)}
        ORDER BY sparse_embedding <=> %s, id
        LIMIT %s
    """
    params: list = [tenant, status]
    if types:
        params.append(types)
    params.extend([sv, top_k])
    rows = conn.execute(sql, params).fetchall()
    return [r[0] for r in rows]


def _type_filter(types: list[str] | None) -> str:
    if not types:
        return ""
    return "AND asset_type = ANY(%s::text[])"
