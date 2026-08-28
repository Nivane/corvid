-- paradedb_bm25.sql (可选，参考)
-- 仅在 ParadeDB pg_search 镜像下使用：真 BM25 + jieba 中文分词。
-- 启用方式: 在语义层建库后手动执行本文件（或放入 db/init 并切换 paradedb profile）
-- 注意: AGPL-3.0 社区版 / 企业版需商业授权，见 docs/design.md §选型决策
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pg_search') THEN
        CREATE EXTENSION IF NOT EXISTS pg_search;
    END IF;
END $$;

-- 建 ParadeDB BM25 索引（同表上可与 pgvector 的 HNSW 并存，二者互不冲突）
-- 中文用 jieba 分词：text ||| 'query'（BM25 匹配），tokenizer 用 jieba 需要 parade 配置
CREATE INDEX IF NOT EXISTS idx_semantic_assets_bm25
    ON semantic_assets
    USING paradedb.bm25 (id, title, body)
    WITH (key_field = 'id');

-- 查询示例（真 BM25 + 中文 jieba）：
--   SELECT * FROM semantic_assets
--   WHERE body ||| '营收 报表' ORDER BY paradedb.score(id) DESC LIMIT 20;
-- 三路融合时把本路作为 RRF 的一个 branch，替代/增强原生 tsvector 路。
