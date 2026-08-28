-- 001_extensions.sql
-- 由 docker-entrypoint-initdb.d 在首次启动时执行（仅 pgvector 镜像，保证可用）
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 中文全文检索扩展（zhparser / pg_jieba / jieba）由自定义镜像提供，见 docs/design.md §中文分词
-- 此处以 zhparser 为例，若扩展不可用会自动跳过
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'zhparser') THEN
        CREATE EXTENSION IF NOT EXISTS zhparser;
        IF NOT EXISTS (SELECT 1 FROM pg_ts_config WHERE cfgname = 'chinese') THEN
            CREATE TEXT SEARCH CONFIGURATION chinese (PARSER = zhparser);
            ALTER TEXT SEARCH CONFIGURATION chinese ADD MAPPING FOR n,v,a,i,e,l WITH simple;
            COMMENT ON TEXT SEARCH CONFIGURATION chinese IS 'zhparser 中文分词配置';
        END IF;
    END IF;
END $$;
