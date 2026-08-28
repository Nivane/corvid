# 生产部署形态：embedding/reranker GPU 或 API 化

> 目标：给出 corvid 检索服务的**生产级部署形态**。核心结论：
> **PG 端三路召回 + RRF 已证明 ms 级，模型推理（embedding/reranker）是唯一延迟大头，必须外置到 GPU 或 API。**

---

## 1. 总体拓扑

```
                     ┌────────────────────────────────────────────┐
  agent / 业务方 ───▶ │  corvid API 服务（FastAPI, 无状态, 水平扩展）│
                     │   /v1/search  /v1/ingest  /healthz          │
                     └───────┬──────────────┬──────────────────────┘
                             │              │
                     PG 召回（ms 级）        │ 模型推理（外置）
   ┌───────────────┐         │              ▼
   │ PostgreSQL    │◀────────┘   ┌──────────────────────────┐
   │ pgvector+tsv  │  三路+RRF    │  选项 A: 本地 GPU(torch)  │
   │ HNSW/GIN      │             │  选项 B: 模型服务(TEI/vLLM)│
   │ (托管 RDS)    │             │  选项 C: 托管 API(推荐起步)│
   └───────────────┘             └──────────────────────────┘
```

**延迟预算（实测：本机 Mac CPU 单查 ~14s 全部是模型推理，PG 端 <20ms）**
| 环节 | 目标 P99 |
|---|---|
| PG 三路召回 + RRF | < 20ms |
| embedding 单条（GPU/API） | < 30ms |
| rerank 20→5（GPU/API，1 批） | < 50ms |
| 端到端 | < 120ms |

---

## 2. 模型推理三形态（决策表）

| | A. 本地 GPU（torch） | B. 专用模型服务（TEI / vLLM） | C. 托管 API（推荐起步） |
|---|---|---|---|
| 说明 | bge-m3/reranker 直接跑在推理机 GPU | 用 HuggingFace TEI / vLLM 部署，HTTP 暴露 embedding+rerank | SiliconFlow / Cohere / 阿里云百炼 等 |
| 延迟 | 低（同机） | 低（同 VPC） | 中（公网/专线） |
| 成本 | 一次性 GPU + 运维 | GPU + 运维 | 按量，起步最低 |
| 运维 | 高（模型管理/升级/多卡） | 中 | 无 |
| 数据合规 | 最好（全内网） | 好 | 需评估出网/数据出境 |
| corvid 配置 | `EMBEDDING_BACKEND=bge-m3`<br>`RERANKER_BACKEND=bge-reranker` | 需扩展 HTTP provider | `EMBEDDING_BACKEND=openai`（dense）<br>`RERANKER_BACKEND=api`（rerank） |

**建议**：起步用 C（API 化，零 GPU 投入验证质量）；规模/合规要求上来后切 B（内网模型服务，dense 走 embedding 端点、rerank 走 rerank 端点）；追求极致内网低延迟再考虑 A。

---

## 3. API 化配置（推荐起步形态）

```bash
# .env
EMBEDDING_BACKEND=openai                # dense 走 OpenAI 兼容 embedding API
OPENAI_BASE_URL=https://api.siliconflow.cn/v1
OPENAI_API_KEY=sk-...
OPENAI_EMBEDDING_MODEL=BAAI/bge-m3       # 或 text-embedding-3-large 等

RERANKER_BACKEND=api                     # rerank 走 Cohere 兼容接口
RERANK_API_URL=https://api.siliconflow.cn/v1/rerank
RERANK_API_KEY=sk-...
RERANK_API_MODEL=BAAI/bge-reranker-v2-m3
```

> 注意：API embedding 通常只返回 dense，**sparse 路会自动留空**（`OpenAICompatProvider`），
> 由关键词路 + dense 路兜底。若想保留 sparse，需 bge-m3 原生端点或本地部署。

### 本地 GPU 配置（选项 A）
```bash
EMBEDDING_BACKEND=bge-m3
EMBEDDING_MODEL=/models/bge-m3           # 本地模型路径，避免重复下载
RERANKER_BACKEND=bge-reranker
RERANKER_MODEL=/models/bge-reranker-v2-m3
```

---

## 4. 生产化清单

### P0 已落地（可上线最小集，本地已实测）
- **DB 连接池**：`psycopg_pool`（`db.get_pool()` + `conn_cm()`），API 端点走池；`DB_POOL_MIN/MAX` 可调。
  实测 15 并发全部 200、连接数受池上限约束。
- **API 鉴权**：`API_KEYS`（逗号分隔），`/v1/search`、`/v1/ingest` 强制校验
  （`Authorization: Bearer <key>` 或 `X-API-Key`）；未配置时开发模式放行并告警。
  实测：无 key / 错 key → 401，正确 key → 200。
- **运行时降级**：embedding 或 rerank 调用失败自动回退（关键词路 / RRF 排序），不抛 500；
  响应体 `degraded` 字段标识降级项（`embedding` / `rerank`）。实测：模型加载失败、rerank API 不可达均正常返回。
- **多环境配置**：`APP_ENV=dev|staging|prod` 时叠加读取 `.env.{APP_ENV}`（覆盖 `.env` 公共基线）。
  实测：`APP_ENV=prod` 正确读取 `.env.prod` 的 DATABASE_URL。

### PostgreSQL（PG 端本就 ms 级，做好这几点即可）
- **托管 RDS**（pgvector 内置）：阿里/腾讯 RDS、Neon、Supabase、AWS RDS；开启自动备份 + PITR。
- **索引**：`CREATE INDEX CONCURRENTLY` 建 HNSW/GIN，避免阻塞写；`maintenance_work_mem` 调大加快构建。
- **连接池**：✅ 已接入 `psycopg_pool`（`conn_cm()`），替代每请求新建连接。
- **监控**：`pg_stat_statements`、PgHero；向量索引尺寸 `pg_size_pretty`；recall 对照（`enable_indexscan=off`）。
- 规模 >1M 或过滤比例高：考虑 `halfvec` / 二进制量化 / 表分区（见 design.md）。

### API 服务
- 无状态、水平扩展；`uvicorn --workers N` 或 gunicorn；前面挂 LB。
- **本地模型后端时 workers=1**（模型单实例，避免显存碎片）；API 后端时可按 CPU 并发调大。
- 可选：检索结果短 TTL 缓存（同 query + 同 tenant + 语义层版本号）。

### 摄取（ingest）异步化
- 语义层更新走队列（Kafka/Redis Stream）→ `/v1/ingest` 批量；`asset_key` 幂等 upsert。
- embedding 批量提交（模型 batch），写入 PG 同事务。

---

## 5. 部署步骤（Docker）

```bash
# 构建无模型 API 镜像（embedding/rerank 走 API 或外置模型服务）
docker build -f db/docker/Dockerfile.api -t corvid-api .

# 运行
docker run -d --name corvid-api -p 8000:8000 \
  --env-file .env corvid-api
```

K8s 部署：Deployment（HPA 按 QPS）+ Service + 连托管 RDS；模型服务单独 Deployment（GPU）。

---

## 6. 灰度与回滚
- **模型升级灰度**：embedding 模型升级需重灌向量（`payload.embedding_model` 标记版本，双表灰度）；reranker 可即时切换（只影响排序，不动索引）。
- **后端切换**：A/B/C 三形态仅改 `.env` 配置，代码不变。
- **回滚**：reranker 回 `none`（降级为 RRF 排序）；embedding 回旧模型 + 旧向量表。

---

## 7. 关键约束提醒
- `rerank_api_key` / `OPENAI_API_KEY` 走密钥管理（K8s Secret / 云 KMS），**勿入库**。
- 出网 API 需合规评审（数据出境）；内网合规优先选 B/A。
- API 化后 sparse 路缺失 → 评测集需复测（dense + keyword 是否仍满足 recall）。
