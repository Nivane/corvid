from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import psycopg
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

from .config import Settings, get_settings

_pool: ConnectionPool | None = None


def _configure(conn: psycopg.Connection) -> None:
    """每个池化连接初始化：注册 pgvector 适配器 + autocommit。"""
    conn.autocommit = True
    register_vector(conn)


def get_pool() -> ConnectionPool:
    """懒加载全局连接池（生产 API 路径使用，避免每请求新建连接）。"""
    global _pool
    if _pool is None:
        s = get_settings()
        _pool = ConnectionPool(
            s.database_url,
            min_size=s.db_pool_min,
            max_size=s.db_pool_max,
            configure=_configure,
            open=True,
        )
    return _pool


def connect(settings: Settings | None = None) -> psycopg.Connection:
    """一次性直连（CLI/离线工具用）；API 服务请用 conn_cm() 走池。"""
    settings = settings or get_settings()
    conn = psycopg.connect(settings.database_url, autocommit=True)
    register_vector(conn)
    return conn


@contextmanager
def conn_cm() -> Iterator[psycopg.Connection]:
    """从连接池取连接（用后归还）。API 端点推荐用法。"""
    with get_pool().connection() as conn:
        yield conn


def init_extensions(conn: psycopg.Connection) -> None:
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")


def apply_migrations(conn: psycopg.Connection, path: str = "migrations") -> None:
    import pathlib

    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
    )
    applied = {
        r[0] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    for file in sorted(pathlib.Path(path).glob("0*.sql")):
        name = file.name
        if name in applied:
            continue
        conn.execute(file.read_text())
        conn.execute(
            "INSERT INTO schema_migrations (version) VALUES (%s)", (name,)
        )
