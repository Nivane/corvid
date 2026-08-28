from __future__ import annotations

import os
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ASSET_TYPES = ("document_chunk", "sql_template", "spec", "semantic_model", "metadata")


def _env_files() -> tuple[str, ...]:
    """多环境配置：先读 .env 作为公共基线，再叠加 .env.{APP_ENV}（后者覆盖前者）。"""
    files = [".env"]
    env = os.getenv("APP_ENV")
    if env:
        files.append(f".env.{env}")
    return tuple(files)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_env_files(), extra="ignore")

    app_env: str = Field(default="dev")

    database_url: str = Field(
        default="postgresql://corvid:corvid@localhost:5432/corvid"
    )
    db_pool_min: int = Field(default=1)
    db_pool_max: int = Field(default=10)

    api_keys: str = Field(default="")  # 逗号分隔；为空=开发模式不鉴权（启动时告警）

    embedding_backend: str = Field(default="random")  # bge-m3 | openai | random
    embedding_model: str = Field(default="BAAI/bge-m3")
    embedding_dim: int = Field(default=1024)
    sparse_dim: int = Field(default=1000000)  # bge-m3 lexical 空间上限（sparse 只存非零）

    openai_api_key: str | None = None
    openai_base_url: str | None = None
    openai_embedding_model: str = "text-embedding-3-large"

    reranker_backend: str = Field(default="none")  # bge-reranker | api | none
    reranker_model: str = Field(default="BAAI/bge-reranker-v2-m3")
    rerank_api_url: str = Field(default="https://api.siliconflow.cn/v1/rerank")
    rerank_api_key: str | None = None
    rerank_api_model: str = Field(default="BAAI/bge-reranker-v2-m3")

    rrf_k: int = 60
    branch_top_k: int = 20
    final_top_k: int = 5

    # 默认开启：pg_search 可用时 keyword 路走真 BM25（pdb.jieba），缺省自动回退 tsvector+ts_rank_cd
    use_paradedb: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
