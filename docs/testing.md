# corvid 测试指南

> 一条命令跑通全部测试。三个 PG 环境并行：`5432` 默认(pgvector+tsvector) / `5433` zhparser 中文 / `5434` ParadeDB 真 BM25。

## 0. 前置

```bash
cd /Users/zhaolipan/hub/corvid
source .venv/bin/activate   # 或直接用 uv run

# 依赖（uv 管理）
uv sync --all-extras

# .env 配置（本地模型: bge-m3 + bge-reranker）
cp .env.example .env   # 首次；已有 .env 则检查内容

# 容器（三个可选 profile，可并行）
docker compose up -d postgres                       # 5432 默认
docker compose --profile zhparser up -d postgres-zh # 5433 中文(需先构建镜像)
docker compose --profile paradedb up -d paradedb    # 5434 BM25
```

> 中文/BM25 镜像首次需构建/拉取：
> `docker build -f db/docker/Dockerfile.pg18-zhparser -t corvid/pg-zhparser .`
> （paradedb 镜像直接 `docker compose --profile paradedb pull`）

## 1. 初始化 + 种子数据（每个库各跑一次）

```bash
# 5432 默认
uv run corvid init && uv run corvid seed

# 5433 zhparser
DATABASE_URL="postgresql://corvid:corvid@localhost:5433/corvid" uv run corvid init
DATABASE_URL="postgresql://corvid:corvid@localhost:5433/corvid" uv run corvid seed

# 5434 ParadeDB（迁移 004 自动建 BM25 索引）
DATABASE_URL="postgresql://corvid:corvid@localhost:5434/corvid" uv run corvid init
DATABASE_URL="postgresql://corvid:corvid@localhost:5434/corvid" uv run corvid seed
```

## 2. 混合检索（search）

```bash
# 5432 默认（tsvector 关键词）
uv run corvid search "上周 GMV 是多少" --types semantic_model,sql_template
uv run corvid search "各渠道占比" --json

# 5433 zhparser 中文
DATABASE_URL="postgresql://corvid:corvid@localhost:5433/corvid" uv run corvid search "客单价"

# 5434 ParadeDB 真 BM25（keyword_engine 应显示 paradedb_bm25）
DATABASE_URL="postgresql://corvid:corvid@localhost:5434/corvid" USE_PARADEDB=true uv run corvid search "复购率"

# 回退验证：无 pg_search 的库即使开 USE_PARADEDB 也自动回退 tsvector
DATABASE_URL="postgresql://corvid:corvid@localhost:5432/corvid" USE_PARADEDB=true uv run corvid search "复购率"
```

## 3. 离线评测（A/B 对比）

```bash
# 5432 默认基线
uv run corvid eval

# 5433 zhparser
DATABASE_URL="postgresql://corvid:corvid@localhost:5433/corvid" uv run corvid eval

# 5434 ParadeDB BM25
DATABASE_URL="postgresql://corvid:corvid@localhost:5434/corvid" USE_PARADEDB=true uv run corvid eval
```

预期（demo 评测集 12 条，详见 `evalsets/RESULTS.md`）：

| keyword recall@5 | 5432 | 5433 zhparser | 5434 BM25 |
|---|---|---|---|
| | ~0.17 | ~0.33 | **~0.97** |

## 4. API 服务

```bash
uv run corvid serve --port 8000

# 健康检查
curl -s localhost:8000/healthz

# 检索
curl -s -X POST localhost:8000/v1/search -H 'Content-Type: application/json' \
  -d '{"query":"各渠道占比","types":["sql_template","semantic_model"]}'

# 摄取
curl -s -X POST localhost:8000/v1/ingest -H 'Content-Type: application/json' \
  -d '{"tenant":"demo","assets":[{"asset_type":"metadata","asset_key":"table:x","title":"测试表","body":"测试表描述"}]}'
```

## 5. 单测

```bash
uv run pytest                    # 纯函数单测（RRF + API 鉴权）
RUN_DB_TESTS=1 uv run pytest     # 数据库冒烟（需容器已启动）
```

## 5b. P0 生产化验证（本地可复测）

```bash
# 鉴权：起服务带 API_KEYS
API_KEYS="test-key-1" uv run corvid serve --port 8000 &
curl -si -X POST localhost:8000/v1/search -H 'Content-Type: application/json' -d '{"query":"复购率"}' | head -1   # 401
curl -si -X POST localhost:8000/v1/search -H 'Content-Type: application/json' -H 'Authorization: Bearer test-key-1' -d '{"query":"复购率"}' | head -1   # 200

# 连接池：15 并发，连接数受 DB_POOL_MAX 约束
seq 1 15 | xargs -P 15 -I{} curl -s -o /dev/null -w "%{http_code} " -X POST localhost:8000/v1/search -H 'Content-Type: application/json' -H 'Authorization: Bearer test-key-1' -d '{"query":"复购率"}'

# 降级（embedding 故障 → 关键词路兜底，响应 degraded=['embedding']）
EMBEDDING_BACKEND=bge-m3 EMBEDDING_MODEL="BAAI/nonexistent" uv run corvid search "复购率"

# 降级（rerank 故障 → RRF 兜底，degraded=['rerank']）
RERANKER_BACKEND=api RERANK_API_URL="http://127.0.0.1:1/rerank" uv run corvid search "复购率"

# 多环境：.env.prod 覆盖 .env
printf 'DATABASE_URL=postgresql://corvid:corvid@localhost:5433/corvid\n' > .env.prod
APP_ENV=prod uv run corvid search "客单价"   # 应连 5433
rm .env.prod
```

## 6. 生产部署形态切换（可选）

```bash
# 本地 GPU / CPU 模型
EMBEDDING_BACKEND=bge-m3  RERANKER_BACKEND=bge-reranker

# API 化（推荐生产起步，见 docs/deployment.md）
EMBEDDING_BACKEND=openai  RERANKER_BACKEND=api
#   OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_EMBEDDING_MODEL
#   RERANK_API_URL / RERANK_API_KEY / RERANK_API_MODEL
```

> 注意：`.env` 默认本地模型，Mac CPU 单条检索约 14s（模型推理占大头，PG 端 ms 级）。
