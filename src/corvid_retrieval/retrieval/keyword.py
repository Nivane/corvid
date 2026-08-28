from __future__ import annotations


def pick_search_configs(conn, query: str) -> list[str]:
    """选择关键词路检索的分词配置。

    统一索引策略：所有行用 'chinese'(zhparser) 索引（对中英混合/SQL 均适用）；
    无 zhparser 环境回退 'simple'。
    """
    if _config_exists(conn, "chinese"):
        return ["chinese"]
    return ["simple"]


def _config_exists(conn, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM pg_ts_config WHERE cfgname = %s", (name,)
    ).fetchone()
    return row is not None


def paradedb_enabled(conn) -> bool:
    """pg_search 扩展是否已启用（ParadeDB 镜像）。"""
    row = conn.execute(
        "SELECT 1 FROM pg_extension WHERE extname = 'pg_search'"
    ).fetchone()
    return row is not None


def keyword_branch(
    conn,
    query: str,
    configs: list[str] | None = None,
    *,
    tenant: str = "default",
    types: list[str] | None = None,
    top_k: int = 20,
    status: str = "active",
    use_bm25: bool = False,
) -> list[int]:
    """关键词路，返回按分数排序的 id。

    use_bm25=True 且 pg_search 可用时走 ParadeDB 真 BM25（pdb.score）；
    否则走原生 tsvector + ts_rank_cd（近似 BM25）。
    """
    if not query.strip():
        return []
    if use_bm25 and paradedb_enabled(conn):
        return keyword_branch_bm25(
            conn, query, tenant=tenant, types=types, top_k=top_k, status=status
        )
    return keyword_branch_tsvector(conn, query, configs, tenant=tenant, types=types, top_k=top_k, status=status)


def keyword_branch_bm25(
    conn,
    query: str,
    *,
    tenant: str = "default",
    types: list[str] | None = None,
    top_k: int = 20,
    status: str = "active",
) -> list[int]:
    """ParadeDB 精准 BM25 路：body ||| query，按 pdb.score(id) 排序。

    需迁移 004 已建 idx_semantic_assets_bm25（pdb.jieba 分词）。
    """
    sql = f"""
        SELECT id
        FROM semantic_assets
        WHERE body ||| %s
          AND tenant_id = %s
          AND status = %s
        {_type_filter(types)}
        ORDER BY pdb.score(id) DESC, id
        LIMIT %s
    """
    params: list = [query, tenant, status]
    if types:
        params.append(types)
    params.append(top_k)
    rows = conn.execute(sql, params).fetchall()
    return [r[0] for r in rows]


def keyword_branch_tsvector(
    conn,
    query: str,
    configs: list[str] | None = None,
    *,
    tenant: str = "default",
    types: list[str] | None = None,
    top_k: int = 20,
    status: str = "active",
) -> list[int]:
    """原生 tsvector 关键词路，按 config 逐个检索并保序去重合并。

    返回按 ts_rank_cd 排序的 id。configs 为 None 时自动选择（见 pick_search_configs）。
    """
    if not query.strip():
        return []
    if configs is None:
        configs = pick_search_configs(conn, query)

    merged: list[int] = []
    seen: set[int] = set()
    for config in configs:
        tsquery = f"plainto_tsquery('{config}', %s)"
        sql = f"""
            SELECT id
            FROM semantic_assets,
                 {tsquery} AS q
            WHERE body_tsv @@ q
              AND tenant_id = %s
              AND status = %s
            {_type_filter(types)}
            ORDER BY ts_rank_cd(body_tsv, q) DESC, id
            LIMIT %s
        """
        params: list = [query, tenant, status]
        if types:
            params.append(types)
        params.append(top_k)
        for (doc_id,) in conn.execute(sql, params).fetchall():
            if doc_id not in seen:
                seen.add(doc_id)
                merged.append(doc_id)
    return merged


def _type_filter(types: list[str] | None) -> str:
    if not types:
        return ""
    return "AND asset_type = ANY(%s::text[])"
