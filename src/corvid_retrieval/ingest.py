from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from psycopg.types.json import Jsonb

from .config import ASSET_TYPES
from .db import connect
from .embed import get_provider, sparse_to_db

SEARCH_CONFIGS = {"chinese", "simple", "english"}


@dataclass
class Asset:
    asset_type: str
    asset_key: str
    title: str
    body: str
    payload: dict[str, Any] | None = None
    tags: list[str] | None = None
    source: str | None = None
    version: str | None = None
    search_config: str = "chinese"

    def __post_init__(self) -> None:
        if self.asset_type not in ASSET_TYPES:
            raise ValueError(f"未知资产类型: {self.asset_type}")
        if self.search_config not in SEARCH_CONFIGS:
            raise ValueError(f"未知分词配置: {self.search_config}")


def _render(provider, assets: list[Asset]) -> list[tuple]:
    embeddings = provider.embed([a.body for a in assets])
    rows = []
    for asset, emb in zip(assets, embeddings):
        sparse = sparse_to_db(emb.sparse)
        rows.append(
            (
                asset.asset_type,
                asset.asset_key,
                asset.title,
                asset.body,
                emb.dense,
                sparse,
                Jsonb(asset.payload or {}),
                asset.tags or [],
                asset.source,
                asset.version,
                asset.search_config,
            )
        )
    return rows


def upsert_assets(assets: list[Asset], conn=None, tenant: str = "default") -> int:
    """幂等 upsert（tenant+type+key 唯一），同库事务，改完即检索可见。"""
    conn = conn or connect()
    provider = get_provider()
    rows = _render(provider, assets)
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO semantic_assets
                (tenant_id, asset_type, asset_key, title, body,
                 dense_embedding, sparse_embedding, payload, tags,
                 source, version, search_config)
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, asset_type, asset_key) DO UPDATE SET
                title = EXCLUDED.title,
                body = EXCLUDED.body,
                dense_embedding = EXCLUDED.dense_embedding,
                sparse_embedding = EXCLUDED.sparse_embedding,
                payload = EXCLUDED.payload,
                tags = EXCLUDED.tags,
                source = EXCLUDED.source,
                version = EXCLUDED.version,
                search_config = EXCLUDED.search_config,
                status = 'active'
            """,
            [(tenant, *r) for r in rows],
        )
    return len(rows)
