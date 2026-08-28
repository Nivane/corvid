from __future__ import annotations

import psycopg
from pgvector.psycopg import register_vector

from .config import Settings, get_settings


def connect(settings: Settings | None = None) -> psycopg.Connection:
    settings = settings or get_settings()
    conn = psycopg.connect(settings.database_url, autocommit=True)
    register_vector(conn)
    return conn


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
