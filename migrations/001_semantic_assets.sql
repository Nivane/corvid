-- 001_semantic_assets.sql
-- corvid 统一语义层检索索引：文档 / SQL模板 / spec / semantic model / 元数据
-- 单表多态 + payload JSONB：五类资产统一检索，类型特定字段放 payload

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 资产类型：保持为 text + CHECK，便于后续扩展新类型（如 metric/dashboard/tool）
-- document_chunk : 文档切片（RAG 语料）
-- sql_template   : SQL 模板（含参数占位符、参数元数据、统计信息）
-- spec           : ossie spec 实现 / 能力规范
-- semantic_model : 语义模型（指标、维度、关系、别名）
-- metadata       : 元数据（表/列/数据集描述、血缘、owner）
CREATE TABLE semantic_assets (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id        TEXT NOT NULL DEFAULT 'default',
    asset_type       TEXT NOT NULL CHECK (
        asset_type IN ('document_chunk', 'sql_template', 'spec', 'semantic_model', 'metadata')
    ),
    asset_key        TEXT NOT NULL,                      -- 语义层对象稳定 id（幂等 upsert 用）
    title            TEXT NOT NULL,                      -- 短标题（列表展示 / 关键词路优先字段）
    body             TEXT NOT NULL,                      -- 检索主文本（拼接后的可检索内容）
    body_tsv         TSVECTOR,                           -- 由触发器维护
    search_config    TEXT NOT NULL DEFAULT 'simple',     -- 中文用 'chinese'（zhparser），英文 'simple'/'english'
    dense_embedding  VECTOR(1024),                       -- bge-m3 dense（1024 维）
    sparse_embedding SPARSEVEC(1000000),                 -- bge-m3 lexical（非零元素≤1000，声明大维度以容纳 token id）
    payload          JSONB NOT NULL DEFAULT '{}',        -- 类型特定字段，见 docs/design.md §数据模型
    tags             TEXT[] NOT NULL DEFAULT '{}',
    source           TEXT,                               -- 来源（路径 / schema.table / api）
    version          TEXT,
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived', 'deprecated')),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, asset_type, asset_key)
);

COMMENT ON TABLE semantic_assets IS
    '统一语义层检索索引。五类语义层资产单表多态存储，供混合检索统一查询。';

-- 触发器：维护 body_tsv（避免生成列不可变性问题，且 config 可逐行指定）
-- 缺失的分词配置（如 zhparser 未安装时的 'chinese'）自动回退 'simple'
CREATE OR REPLACE FUNCTION semantic_assets_set_tsv() RETURNS trigger AS $$
DECLARE
    cfg text;
BEGIN
    cfg := NEW.search_config;
    IF NOT EXISTS (SELECT 1 FROM pg_ts_config WHERE cfgname = cfg) THEN
        cfg := 'simple';
    END IF;
    NEW.body_tsv := to_tsvector(cfg::regconfig, NEW.body);
    RETURN NEW;
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_semantic_assets_tsv ON semantic_assets;
CREATE TRIGGER trg_semantic_assets_tsv
    BEFORE INSERT OR UPDATE OF body, search_config ON semantic_assets
    FOR EACH ROW EXECUTE FUNCTION semantic_assets_set_tsv();

CREATE OR REPLACE FUNCTION semantic_assets_touch_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_semantic_assets_updated_at ON semantic_assets;
CREATE TRIGGER trg_semantic_assets_updated_at
    BEFORE UPDATE ON semantic_assets
    FOR EACH ROW EXECUTE FUNCTION semantic_assets_touch_updated_at();

-- ===== 检索索引 =====
-- 1) 向量 ANN：dense 走 HNSW cosine（bge-m3 已归一化）
CREATE INDEX IF NOT EXISTS idx_semantic_assets_dense
    ON semantic_assets USING hnsw (dense_embedding vector_cosine_ops);

-- 2) 稀疏向量 ANN：bge-m3 lexical 权重（sparsevec_cosine_ops，非零元素 ≤ 1000）
CREATE INDEX IF NOT EXISTS idx_semantic_assets_sparse
    ON semantic_assets USING hnsw (sparse_embedding sparsevec_cosine_ops);

-- 3) 关键词：tsvector GIN（中文 zhparser / 英文 simple）
CREATE INDEX IF NOT EXISTS idx_semantic_assets_tsv
    ON semantic_assets USING gin (body_tsv);

-- 4) 标签 / 类型 / 租户过滤
CREATE INDEX IF NOT EXISTS idx_semantic_assets_tags     ON semantic_assets USING gin (tags);
CREATE INDEX IF NOT EXISTS idx_semantic_assets_payload  ON semantic_assets USING gin (payload jsonb_path_ops);
CREATE INDEX IF NOT EXISTS idx_semantic_assets_tenant_type ON semantic_assets (tenant_id, asset_type);
CREATE INDEX IF NOT EXISTS idx_semantic_assets_status   ON semantic_assets (status);
