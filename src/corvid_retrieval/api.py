"""FastAPI 服务：生产部署形态的 stateless API 层。

- 无状态；DB 连接走 psycopg_pool（conn_cm），避免每请求新建连接。
- 鉴权：配置 API_KEYS（逗号分隔）后 /v1/* 强制校验；为空=开发模式（启动时告警）。
- 模型推理（embedding/rerank）通过后端配置外置：本地 GPU 或 API；失败自动降级（见 service.py）。
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from .config import ASSET_TYPES, get_settings
from .db import conn_cm
from .ingest import Asset, upsert_assets
from .service import search

logger = logging.getLogger("corvid.api")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    if not _api_keys():
        logger.warning("API_KEYS 未配置，/v1/* 处于开发模式（无鉴权）。生产环境请设置。")
    yield


app = FastAPI(title="corvid retrieval", version="0.1.0", lifespan=_lifespan)


class SearchRequest(BaseModel):
    query: str
    types: list[str] | None = None
    tenant: str = "default"
    top_k: int | None = None
    branch_top_k: int | None = None
    weights: dict[str, float] | None = None
    rerank: bool = True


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


class IngestRequest(BaseModel):
    assets: list[IngestAsset]
    tenant: str = "default"


def _api_keys() -> list[str]:
    return [k.strip() for k in get_settings().api_keys.split(",") if k.strip()]


def require_api_key(
    authorization: str = Header(default=""),
    x_api_key: str = Header(default=""),
) -> None:
    keys = _api_keys()
    if not keys:
        return  # 开发模式（未配置 key），启动时已告警
    token = ""
    if authorization.startswith("Bearer "):
        token = authorization[len("Bearer ") :].strip()
    elif x_api_key:
        token = x_api_key.strip()
    if token not in keys:
        raise HTTPException(status_code=401, detail="invalid or missing api key")


@app.get("/healthz")
def healthz() -> dict:
    with conn_cm() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.post("/v1/search", dependencies=[Depends(require_api_key)])
def search_endpoint(req: SearchRequest) -> dict:
    with conn_cm() as conn:
        return search(
            req.query,
            conn=conn,
            tenant=req.tenant,
            types=req.types,
            weights=req.weights,
            branch_top_k=req.branch_top_k,
            final_top_k=req.top_k,
            rerank=req.rerank,
        )


@app.post("/v1/ingest", dependencies=[Depends(require_api_key)])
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
    with conn_cm() as conn:
        n = upsert_assets(assets, conn=conn, tenant=req.tenant)
    return {"ingested": n}
