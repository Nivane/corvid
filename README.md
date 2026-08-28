# corvid —— 基于 PostgreSQL 的语义层混合检索

面向 data agent 语义层（**文档 / SQL 模板 / spec 实现 / semantic model / 元数据**）的统一混合检索引擎：
PG 内三路召回（关键词 + dense + sparse）→ RRF 融合 → 应用层 cross-encoder 精排。

> 详细设计、选型决策与 trade-off 见 **[docs/design.md](docs/design.md)**（含事实核正：`pg_hybrid` 并非生产库等关键结论）。

## 技术栈（生产基线）

| 层 | 选型 |
|---|---|
| 向量 ANN | **pgvector** v0.8.6（HNSW dense + `sparsevec`） |
| 关键词 | **ParadeDB `pg_search` 真 BM25 + jieba**（主路径，默认开启；无 pg_search 环境自动回退 tsvector + zhparser） |
| 向量化 | **bge-m3**（dense 1024 + sparse lexical，中英混合） |
| 融合 | **RRF**（`weight/(k+rank)`，Python 侧，可选 SQL 侧） |
| 精排 | 应用层 **bge-reranker-v2-m3**（cross-encoder） |

## 快速开始

> 项目由 **uv** 管理（`uv sync` / `uv run`）。无需预装 uv 时可 `pip install uv`。

```bash
# 1. 启动 PG —— 关键词路主路径是 ParadeDB 真 BM25（含 pgvector）:
docker compose --profile paradedb up -d paradedb    # 端口 5434（推荐生产路径）
#   备选：仅 pgvector + tsvector（无 pg_search，自动回退）
#   docker compose up -d postgres                   # 端口 5432
#   docker compose --profile zhparser up -d postgres-zh  # 端口 5433，中文分词
#   （zhparser 镜像需先构建: docker build -f db/docker/Dockerfile.pg18-zhparser -t corvid/pg-zhparser .）

# 2. 安装依赖（ml = bge-m3/reranker，serve = FastAPI 服务）
uv sync --all-extras        # 或 uv sync --extra ml --extra serve
cp .env.example .env        # DATABASE_URL 改为对应端口（5434 / 5432 / 5433）

# 3. 初始化 + 种子数据（迁移 004 自动建 ParadeDB BM25 索引）
uv run corvid init
uv run corvid seed

# 4. 混合检索（keyword_engine 字段显示当前引擎: paradedb_bm25 / tsvector）
uv run corvid search "上周 GMV 是多少" --types semantic_model,sql_template
uv run corvid search "各渠道占比" --json

# 5. 离线评测（Recall@k / MRR / nDCG，对比 keyword/dense/sparse/RRF/rerank）
uv run corvid eval

# 6. 启动 API 服务（生产部署形态见 docs/deployment.md）
uv run corvid serve --port 8000   # 设 API_KEYS 后 /v1/* 强制鉴权；缺省开发模式放行
curl localhost:8000/healthz
curl -X POST localhost:8000/v1/search -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer <API_KEYS 之一>' \
  -d '{"query": "各渠道占比", "types": ["sql_template","semantic_model"]}'
```

未接入真实 embedding 时，`.env` 默认 `EMBEDDING_BACKEND=random` 走确定性伪随机向量，
保证 pipeline 端到端可跑通；接入真实向量：本地 GPU 用 `EMBEDDING_BACKEND=bge-m3`，
API 化用 `EMBEDDING_BACKEND=openai` + `RERANKER_BACKEND=api`（详见 `docs/deployment.md`）。

## 命令

- `corvid init` — 建扩展 + 跑 `migrations/*.sql`（幂等，已应用迁移自动跳过）
- `corvid seed` — 写入 5 类资产演示数据（`src/corvid_retrieval/seed_demo.py`）
- `corvid search "<query>" [--types ...] [--no-rerank] [--json]`
- `corvid eval --evalset evalsets/demo.jsonl` — 离线评测（Recall@k/MRR/nDCG）
- `corvid serve --host 0.0.0.0 --port 8000` — 启动 FastAPI 服务（/v1/search、/v1/ingest、/healthz）
- `corvid stats` — 从 `search_query_log` 统计线上检索指标

## 测试

```bash
uv run pytest                # 纯函数单测（RRF）
RUN_DB_TESTS=1 uv run pytest # 数据库冒烟（需先 docker compose up）
```

## 目录

```
docs/design.md            设计方案（选型/trade-off/架构/schema/管线/评估）
docs/deployment.md        生产部署形态（embedding/reranker GPU 或 API 化）
docs/paradedb-evaluation.md  ParadeDB 升级评审（何时值得引入真 BM25）
migrations/               SQL schema（统一语义层索引 + RRF + query_log）
db/init/                  docker 初始化扩展
db/docker/                zhparser 可选镜像 / 生产 API 镜像
evalsets/                 demo 评测集 + 实测结果
src/corvid_retrieval/     检索服务（ingest / 三路召回 / RRF / 精排 / eval / API / CLI）
```
