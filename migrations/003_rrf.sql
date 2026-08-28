-- 003_rrf.sql
-- 可选：SQL 侧 RRF 融合函数（DB-only 部署 / 无 Python 侧融合时使用）
-- 生产推荐 Python 侧融合（见 docs/design.md §RRF），本函数作为标准 SQL 参考实现。
CREATE OR REPLACE FUNCTION rrf_fuse(
    p_branches jsonb,   -- [{"rows":[{"id":1}], "weight":1.0}, ...] 每个分支已按各自分数排序
    p_k int DEFAULT 60
) RETURNS TABLE (id bigint, score numeric) AS $$
DECLARE
    branch jsonb;
    r jsonb;
    rank int := 0;
    acc numeric;
BEGIN
    CREATE TEMP TABLE _rrf (id bigint, score numeric) ON COMMIT DROP;
    FOR branch IN SELECT * FROM jsonb_array_elements(p_branches) LOOP
        rank := 0;
        FOR r IN SELECT * FROM jsonb_array_elements(branch->'rows') LOOP
            rank := rank + 1;
            INSERT INTO _rrf (id, score)
            VALUES ((r->>'id')::bigint, (branch->>'weight')::numeric / (p_k + rank))
            ON CONFLICT (id) DO UPDATE SET score = _rrf.score + EXCLUDED.score;
        END LOOP;
    END LOOP;
    RETURN QUERY SELECT t.id, t.score FROM _rrf t ORDER BY t.score DESC;
END $$ LANGUAGE plpgsql;

-- 使用示例：
-- SELECT * FROM rrf_fuse(
--   jsonb_build_array(
--     jsonb_build_object('rows', (SELECT jsonb_agg(jsonb_build_object('id', id))
--       FROM (SELECT id FROM semantic_assets WHERE body_tsv @@ plainto_tsquery('simple','营收')
--             ORDER BY ts_rank_cd(body_tsv, plainto_tsquery('simple','营收')) DESC LIMIT 20) t),
--       'weight', 1.0),
--     jsonb_build_object('rows', (SELECT jsonb_agg(jsonb_build_object('id', id))
--       FROM (SELECT id FROM semantic_assets ORDER BY dense_embedding <=> '[0.1,...]' LIMIT 20) t),
--       'weight', 1.0)
--   ), 60);
