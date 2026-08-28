-- 002_search_query_log.sql
-- 检索质量基础设施：agent 实际使用/点击/反馈日志 → 离线评测集与反馈闭环
CREATE TABLE IF NOT EXISTS search_query_log (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    query           TEXT NOT NULL,
    embedding_backend TEXT,
    assets_returned JSONB,          -- 返回的 asset_id[] + score
    top_hit_id      BIGINT,         -- 精排后第一名 asset_id
    clicked_id      BIGINT,         -- agent / 用户实际采用项
    feedback        SMALLINT,       -- -1 差 / 0 中性 / 1 好
    latency_ms      INTEGER,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_query_log_tenant_time
    ON search_query_log (tenant_id, created_at DESC);
