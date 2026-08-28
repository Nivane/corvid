# corvid —— 基于 PostgreSQL 的语义层混合检索

面向 data agent 语义层（**文档 / SQL 模板 / spec 实现 / semantic model / 元数据**）的统一混合检索引擎：
PG 内三路召回（关键词 + dense + sparse）→ RRF 融合 → 应用层 cross-encoder 精排。

> 详细设计、选型决策与 trade-off 见 **[docs/design.md](docs/design.md)**（含事实核正：`pg_hybrid` 并非生产库等关键结论）。

## 技术栈（生产基线）

| 层 | 选型 |
|---|---|
| 向量 ANN | **pgvector** v0.8.6（HNSW dense + `sparsevec`） |
| 关键词 | PG 原生 tsvector + zhparser 中文（可切 **ParadeDB pg_search** 真 BM25 + jieba） |
| 向量化 | **bge-m3**（dense 1024 + sparse lexical，中英混合） |
| 融合 | **RRF**（`weight/(k+rank)`，Python 侧，可选 SQL 侧） |
| 精排 | 应用层 **bge-reranker-v2-m3**（cross-encoder） |

## 快速开始

```bash
# 1. 启动 PG（pgvector 镜像，内置扩展）
docker compose up -d postgres

# 1b. （可选）中文检索：使用 zhparser 镜像（pgvector + zhparser + 业务词典）
#     先构建镜像（首次需联网编译 scws/zhparser）:
#       docker build -f db/docker/Dockerfile.pg18-zhparser -t corvid/pg-zhparser .
#     再以 zhparser profile 启动（端口 5433，独立数据卷）:
#       docker compose --profile zhparser up -d postgres-zh
#     并把 .env 的 DATABASE_URL 改为 5433 端口

# 2. 安装依赖（可选 ml extra 引入 bge-m3 / reranker）
python -m venv .venv && source .venv/bin/activate
pip install -e ".[ml]"
cp .env.example .env

# 3. 初始化 + 种子数据（五类语义层资产）
corvid init
corvid seed

# 4. 混合检索
corvid search "上周 GMV 是多少" --types semantic_model,sql_template
corvid search "各渠道占比" --json

# 5. 离线评测（Recall@k / MRR / nDCG，对比 keyword/dense/sparse/RRF/rerank）
corvid eval
```

未安装 bge-m3 时，`.env` 默认 `EMBEDDING_BACKEND=random` 走确定性伪随机向量，
保证 pipeline 端到端可跑通；接入真实向量只需 `EMBEDDING_BACKEND=bge-m3`。

## 命令

- `corvid init` — 建扩展 + 跑 `migrations/*.sql`（幂等，已应用迁移自动跳过）
- `corvid seed` — 写入 5 类资产演示数据（`src/corvid_retrieval/seed_demo.py`）
- `corvid search "<query>" [--types ...] [--no-rerank] [--json]`
- `corvid eval --evalset evalsets/demo.jsonl` — 离线评测（Recall@k/MRR/nDCG）
- `corvid stats` — 从 `search_query_log` 统计线上检索指标

## 测试

```bash
pytest                    # 纯函数单测（RRF）
RUN_DB_TESTS=1 pytest     # 数据库冒烟（需先 docker compose up）
```

## 目录

```
docs/design.md            设计方案（选型/trade-off/架构/schema/管线/评估）
migrations/               SQL schema（统一语义层索引 + RRF + query_log）
db/init/                  docker 初始化扩展
db/docker/                zhparser 可选镜像
src/corvid_retrieval/     检索服务（ingest / 三路召回 / RRF / 精排 / CLI / 演示数据）
```
