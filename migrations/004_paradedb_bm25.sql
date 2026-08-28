-- 004_paradedb_bm25.sql
-- ParadeDB 精准 BM25 关键词路（方案 B，可切换）
-- 仅当 pg_search 扩展可用时生效；无 ParadeDB 环境自动跳过，keyword 路回退 tsvector + ts_rank_cd。
-- 切换开关: .env 中 USE_PARADEDB=true（service/eval 据此路由）。
-- 中文用 pdb.jieba 分词（词典+统计模型）；备选 pdb.chinese_compatible（英文干净、中文逐字）。
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pg_search') THEN
        CREATE EXTENSION IF NOT EXISTS pg_search;
        CREATE INDEX IF NOT EXISTS idx_semantic_assets_bm25
            ON semantic_assets
            USING paradedb (id, (title::pdb.jieba), (body::pdb.jieba))
            WITH (key_field = 'id');
    END IF;
END $$;

-- 使用示例（三路融合时把本路作为 RRF 的一个 branch，替代/增强 tsvector 路）：
--   SELECT id, pdb.score(id) FROM semantic_assets
--   WHERE body ||| '渠道占比' ORDER BY pdb.score(id) DESC LIMIT 20;
