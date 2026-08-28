"""FastAPI 服务：生产部署形态的 stateless API 层。

无状态：每个请求独立 DB 连接（生产建议接入 psycopg_pool，见 docs/deployment.md）。
模型推理（embedding/rerank）通过后端配置外置：本地 GPU 或 API。
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

from .config import ASSET_TYPES
from .db import connect
from .ingest import Asset, upsert_assets
from .service import search

app = FastAPI(title="corvid retrieval", version="0.1.0")


class SearchRequest(BaseModel):
    query: str
    types: list[str] | None = None
    tenant: str = "default"
    top_k: int | None = None
    branch_top_k: int | None = None
    weights: dict[str, float] | None = None
    rerank: bool = True


class IngestRequest(BaseModel):
    assets: list[IngestAsset]
    tenant: str = "default"


class IngestAsset(BaseModel):
    asset_type: str
    asset_key: str
    title: str
    body: str
    payload: dict[str, Any] | None = None
    tags: list[str] | None = None
    source: str | None = None
    version: str | None = None
    search_config: str = "chinese"


@app.get("/healthz")
def healthz() -> dict:
    conn = connect()
    conn.execute("SELECT 1")
    return {"status": "ok"}


@app.post("/v1/search")
def search_endpoint(req: SearchRequest) -> dict:
    return search(
        req.query,
        tenant=req.tenant,
        types=req.types,
        weights=req.weights,
        branch_top_k=req.branch_top_k,
        final_top_k=req.top_k,
        rerank=req.rerank,
    )


@app.post("/v1/ingest")
def ingest_endpoint(req: IngestRequest) -> dict:
    assets = [
        Asset(
            asset_type=a.asset_type,
            asset_key=a.asset_key,
            title=a.title,
            body=a.body,
            payload=a.payload,
            tags=a.tags,
            source=a.source,
            version=a.version,
            search_config=a.search_config,
        )
        for a in req.assets
    ]
    n = upsert_assets(assets, tenant=req.tenant)
    return {"ingested": n}
