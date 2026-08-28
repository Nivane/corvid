# corvid —— 基于 PostgreSQL 的语义层混合检索设计方案

> 面向 **data agent 语义层**（文档 / SQL 模板 / spec 实现 / semantic model / 元数据）的
> 统一混合检索引擎：PG 内召回 + RRF 融合 + 应用层精排。
> 本文档 = 选型决策（含事实核正）+ 架构 + 数据模型 + 检索管线 + 评估 + 运维 + trade-off。

---

## 0. 一页结论（TL;DR）

- **不存在名为 `pg_hybrid` 的生产级统一混合库**（2026-08 核实）。"统一混合检索"最近似的真实产品是
  ParadeDB `pg_search`，但其原生向量（SPANN）仍标 **beta**。因此不基于不存在的库做架构。
- 采用 **分层、可插拔** 架构，每层用"事实标准 / 成熟稳定"组件：

  | 层 | 选型 | 理由 |
  |---|---|---|
  | 向量 ANN | **pgvector v0.8.6**（HNSW + `sparsevec`） | 唯一"生产默认"，所有托管 RDS 内置，PostgreSQL license |
  | 关键词召回 | **ParadeDB `pg_search` 真 BM25 + jieba**（主路径，默认开启） | 真 BM25 质量上限最高；无 pg_search 环境自动回退 tsvector + zhparser |
  | 向量 | **bge-m3**（dense 1024 维 + sparse lexical，中英混合） | 开源中英混合最强，dense+sparse 双路天然适配 pgvector |
  | 融合 | **SQL CTE / Python 侧 RRF**（`weight/(k+rank)`） | 标准做法，无新增依赖 |
  | 精排 | **应用层 cross-encoder**（bge-reranker-v2-m3） | 大厂一律应用层精排，绝不放 DB；语义层候选集小，成本可控 |

- **三路召回**：关键词（词面）+ dense（语义）+ sparse（词面+语义混合的 lexical 权重）→ RRF → cross-encoder 精排。
  这是当前基于 PG 能做到"最全"的混合检索形态，也是大厂 RAG 的标准姿势。

---

## 1. 背景与目标

### 1.1 场景
data agent 在执行"查数 / 生成 SQL / 调用能力"前，需要从**语义层**检索出正确的"资产"：
- **文档（document_chunk）**：产品/口径/FAQ 语料，RAG 知识
- **SQL 模板（sql_template）**：预置 SQL + 参数占位符 + 参数说明 + 使用统计
- **spec 实现（spec）**：ossie spec / 能力规范实现，结构化的能力描述
- **semantic model**：指标 / 维度 / 关系 / 别名，业务语义模型
- **元数据（metadata）**：表 / 列 / 数据集描述、血缘、owner

### 1.2 与"海量文档检索"的区别（决定技术选型）
| 维度 | 海量文档检索 | 语义层检索（本项目） |
|---|---|---|
| 规模 | 千万~亿级 chunk | **<1M**（语义层资产几万内，文档 chunk 几十万级） |
| 精度要求 | 召回优先 | **命中正确的那一个模板/指标** 优先 → 高精度 + 精排必须 |
| 内容形态 | 长文本 | 结构化 + 短文本 + 代码/SQL 片段 |
| 类型混排 | 单类型 | **五类异构资产统一排序**，agent 再按类型路由 |
| 一致性 | 可接受延迟同步 | 语义层更新即检索可见（同库 ACID） |

结论：<1M 规模下，**单机 PG + HNSW 完全够**，不需要亿级 SPANN/分片/独立向量库。

---

## 2. 选型决策与事实核正（2026-08 实测）

### 2.1 必须澄清的认知（影响正确性）
1. **`pg_hybrid` 不是主流生产库。** GitHub 全站仅有 0-star 个人实验（`daviszhen/pg_hybrid`：columnar+vector+fulltext 存储引擎，C 语言，非生产）与若干 demo。**没有任何生产级统一混合检索库叫这个名字**，请勿作为架构依据。
2. **`pg_bm25` 已不再独立发布。** ParadeDB 已将全文/向量/OLAP 收敛进单一扩展 **`pg_search`**（`pg_analytics` 已归档）。要"真 BM25"就得引入 `pg_search`（或只用其 BM25 能力），并接受 **AGPL-3.0 社区版 license**。
3. **ParadeDB 原生向量目前是 beta**（v0.25.0+ 的 SPANN 索引），官方文档明示，**不是"生产默认"**。故"一体化"路线风险高于收益。
4. **pgvector 是向量 ANN 的事实标准**：v0.8.6，支持 PG 13–18，HNSW/IVFFlat，`vector/halfvec/sparsevec/bit`，迭代扫描（0.8.0+）、二进制量化；AWS RDS、阿里云/腾讯云 RDS、Neon、Supabase、Citus 均内置。**这就是"生产默认"**。

### 2.2 候选方案与 trade-off
| 方案 | 组成 | 优点 | 缺点 | 结论 |
|---|---|---|---|---|
| **A. 分离式标准栈（推荐）** | pgvector + PG 原生 tsvector(+zhparser) + SQL RRF + 应用层精排 | license 干净；托管 RDS 全兼容；零新组件；逐层可插拔 | ts_rank_cd 非"真 BM25"；中文分词需 zhparser 构建 | **生产基线，本方案采用** |
| **B. 分离式增强栈（主路径）** | pgvector(向量) + ParadeDB `pg_search` BM25 路（jieba 中文） + SQL RRF + 应用层精排 | 真 BM25 + 一流中文分词；向量仍用 pgvector（成熟稳定） | 引入 AGPL-3.0 / 商业授权；需自管或专用托管 | **生产默认，已采用**（`USE_PARADEDB=true` 默认，缺 pg_search 自动回退 A） |
| C. ParadeDB 一体化 | `pg_search` BM25 + 原生 SPANN 向量 + 原生 hybrid | 单索引、运维最简 | 向量 beta；AGPL 锁定；生态不成熟 | 暂不采用，跟踪成熟度 |

### 2.3 license 决策表（企业必须前置评审）
| 组件 | license | 商用注意 |
|---|---|---|
| PostgreSQL / pgvector / pg_trgm / zhparser | PostgreSQL / 宽松 | 无约束 |
| ParadeDB `pg_search` 社区版 | **AGPL-3.0** | 网络服务场景有传染风险，需评估；企业版走商业授权 |
| bge-m3 / bge-reranker（BAAI） | MIT | 无约束 |

---

## 3. 总体架构

```
                      ┌────────────────────────────────────────────┐
  agent 请求           │  corvid retrieval service (Python)          │
  ────────────────▶    │  1 查询解析（中英混合）                       │
                      │  2 三路召回：                                  │
                      │     · keyword  (tsvector / ParadeDB BM25)    │
                      │     · dense    (pgvector HNSW cosine)        │
                      │     · sparse   (pgvector sparsevec cosine)   │
                      │  3 RRF 融合  4 类型/租户过滤  5 兜底降级        │
                      │  6 cross-encoder 精排 → top-k                │
                      └──────────────┬─────────────────────────────┘
                                     │ 三路 top-20
                                     ▼
                      ┌─────────────────────────────┐
                      │  PostgreSQL (单库, <1M 规模)  │
                      │  semantic_assets 统一索引表    │
                      │  HNSW(dense/sparse) + GIN    │
                      │  + query_log(反馈闭环)        │
                      └─────────────────────────────┘
                                     ▲
              ingest pipeline（幂等 upsert，同库 ACID 即改即检）
  ─────────── 文档切分 ─ bge-m3 向量化 ─ 语义层资产登记 ─ spec/semantic model 解析 ─

  离线：query_log → 评测集 → 指标(Recall@k/MRR/nDCG) → 参数/权重调优
```

关键设计点：
- **单库单表统一索引**：五类资产一张 `semantic_assets`，混合检索天然跨类型统一排序，agent 按 `asset_type` 路由。
- **召回与精排分离**：PG 只做"召回"（top-20 候选），精排在应用层（cross-encoder 一次性批处理 20 条，延迟可忽略）。
- **可插拔边界**：FTS 层、embedding 后端、reranker 后端都是接口，切换不改上层。

---

## 4. 数据模型（统一语义层索引）

### 4.1 单表多态 vs 分类型表
- **分类型表**：类型间冗余（向量列、tsv、tags…）、混合排序要 UNION/视图，难维护。
- **单表多态（选定）**：`semantic_assets` 统一列 + `payload JSONB` 存类型特定字段 + CHECK 约束。混合排序零代价，新增资产类型不改表（只改 CHECK/枚举）。

### 4.2 表结构（见 `migrations/001_semantic_assets.sql`）
```sql
semantic_assets(
  id, tenant_id, asset_type, asset_key(唯一: tenant+type+key),
  title, body, body_tsv(触发器), search_config('chinese'|'simple'|'english'),
  dense_embedding vector(1024), sparse_embedding sparsevec,
  payload jsonb, tags text[], source, version, status, created_at, updated_at
)
```
索引：`hnsw(dense vector_cosine_ops)`、`hnsw(sparse sparsevec_cosine_ops)`、`gin(body_tsv)`、`gin(tags)`、`gin(payload jsonb_path_ops)`、`btree(tenant_id, asset_type)`。

### 4.3 五类资产的检索文本组装（决定召回质量的核心）
| 资产 | body 拼接规则 | payload 关键字段 |
|---|---|---|
| document_chunk | 标题 + 章节路径 + 正文 + 术语表 | `doc_id, chunk_index, section, embedding_model` |
| sql_template | 模板 SQL + 中文描述 + 参数名列表 + 业务标签 | `sql, params[{name,type,desc,required}], usage_count, avg_latency` |
| spec | 能力名 + 输入/输出 schema + 使用说明 + 版本 | `spec_id, version, input_schema, output_schema, permissions` |
| semantic_model | 指标/维度名 + 别名 + 口径 + 所属主题 + 相关表 | `metric, agg, dims, aliases, expressions, lineage[]` |
| metadata | 表/列名 + 注释 + 类型 + owner + 血缘 | `schema, table, column, datatype, owner, lineage` |

> 原则：**关键词路负责"精确词面"（表名、指标名、SQL 片段、参数名），dense 路负责"语义意图"（口语化提问），sparse 路负责"词面+语义混合"**。三类内容拼进同一个 `body`，一套索引服务全部。

### 4.4 幂等与一致性
- `asset_key`（tenant+type+key）做 upsert，同库事务 → **语义层改完即检索可见**（数据 agent 相比 ES 的天然优势）。
- `status` 支持 active/archived/deprecated，归档项可一键排除。

---

## 5. 检索管线（核心）

### 5.1 查询解析（中英混合）
1. 原始 query 原样进入关键词路（不做翻译，词面保留）。
2. `bge-m3.encode(query)` → dense(1024) + sparse(lexical)。
3. 可选：意图/类型路由（agent 已明确要"SQL"时，直接限定 `asset_type` 并加大该路权重）。

### 5.2 三路召回（各自 top-20）
```sql
-- 路1 关键词（原生 FTS；ParadeDB 则用 body ||| query ORDER BY paradedb.score(id)）
SELECT id, RANK() OVER (ORDER BY ts_rank_cd(body_tsv, q) DESC, id) AS r
FROM semantic_assets, plainto_tsquery(:config, :query) q
WHERE body_tsv @@ q AND tenant_id=:tenant AND status='active'
  [AND asset_type = ANY(:types)]
ORDER BY ts_rank_cd(body_tsv, q) DESC, id LIMIT 20;

-- 路2 dense（HNSW cosine）
SELECT id, RANK() OVER (ORDER BY dense_embedding <=> :dense, id) AS r
FROM semantic_assets
WHERE tenant_id=:tenant AND status='active' [AND asset_type=ANY(:types)]
ORDER BY dense_embedding <=> :dense, id LIMIT 20;

-- 路3 sparse（bge-m3 lexical）
SELECT id, RANK() OVER (ORDER BY sparse_embedding <=> :sparse, id) AS r
FROM semantic_assets
WHERE tenant_id=:tenant AND status='active' [AND asset_type=ANY(:types)]
ORDER BY sparse_embedding <=> :sparse, id LIMIT 20;
```

### 5.3 RRF 融合（`weight / (k + rank)`，k 默认 60）
- **实现位置**：生产用 **Python 侧融合**（`retrieval/rrf.py`）——三路只回 top-20，数据量极小；权重/k 可动态调、可单测；避免 SQL 里 UNION FULL OUTER JOIN 的复杂度。
- **DB-only 部署**：提供标准 SQL 参考实现 `migrations/003_rrf.sql`（`rrf_fuse(jsonb, k)`）。
- **权重**：默认 keyword 1.0 / dense 1.0 / sparse 0.7（bge-m3 lexical 与 dense 相关，略降权）；按资产类型可再加权（如 agent 找 SQL 时 keyword 提到 1.5，因为 SQL 参数/表名是强词面信号）。

### 5.4 兜底降级（agent 场景必须，避免"查不到就乱答"）
| 情形 | 策略 |
|---|---|
| 三路全空 | 降级到 keyword-only 模糊（`ILIKE`/trgm 相似）+ 返回"未找到，建议补充语义层资产" |
| dense 空、keyword 命中 | 直接用 keyword 结果，跳过精排 |
| 命中 < min_recall | 提示 agent 走"补录"流程 |

### 5.5 精排（cross-encoder，应用层）
- 候选 top-20 → `bge-reranker-v2-m3` 打分 → top-5。
- 中文友好、跨语言（中英 query 对中英文档）表现好；20 条一次 batch 推理，P99 增加 ~10–30ms。
- **可选**：类型加权（agent 明确要 SQL 时，sql_template/semantic_model 加成），或 MMR 去重（避免 5 条都是同一文档的 chunk）。

### 5.6 返回结构（agent 可直接消费）
```json
{
  "query": "...", "asset_type": "sql_template",
  "hits": [{
    "id": 42, "asset_type": "sql_template",
    "title": "按日营收趋势", "asset_key": "daily-revenue-trend",
    "score_rrf": 0.0317, "score_rerank": 0.893,
    "payload": {"sql": "SELECT ...", "params": [...]},
    "source": "analytics.revenue"
  }]
}
```

---

## 6. Embedding 选型

| 方案 | dense | sparse | 中英混合 | 部署 | 选型 |
|---|---|---|---|---|---|
| **bge-m3（本地，FlagEmbedding）** | 1024 | lexical 权重 | 最强开源 | 单卡 GPU/CPU 均可 | **生产默认** |
| bge-large-zh / bge-m3 API（企业） | - | - | 中英佳 | API | 有网/合规要求时 |
| OpenAI text-embedding-3-large | 3072(可缩) | 无 | 好 | API | 仅英文场景不选 |

- 维度 **1024**（dense）+ sparse 非零元素 **≤1000**（pgvector sparsevec HNSW 上限）。
- dense **L2 归一化** → 用 cosine（等价内积）。
- 同一模型版本固定（`payload.embedding_model` 记录），升级模型时全量重embed + 双表灰度。

---

## 7. 中文分词

| 方案 | 说明 | 适用 |
|---|---|---|
| **zhparser（scws，推荐起步）** | PG 原生扩展，中文按词切分；镜像 `db/docker/Dockerfile.pg18-zhparser`（含业务词典编译） | 方案 A 默认；大厂托管 RDS（阿里/腾讯/华为）均内置 zhparser |
| **pg_jieba** | 结巴分词，词库可定制，中文质量好 | 需要更强中文时 |
| **ParadeDB jieba（真 BM25）** | 质量上限最高，但 AGPL | 启用方案 B 时 |

**落地方式（本仓库已实现）**：
- `docker compose --profile zhparser up -d postgres-zh`：pgvector + zhparser + 业务词典镜像，
  端口 5433、独立数据卷，`shared_preload_libraries=zhparser` + `zhparser.extra_dicts` 经 compose command 注入。
- **业务词典** `db/dicts/biz_terms.txt`（`词\t词频\tidf\t词性`），构建时用 `scws-gen-dict` 编译为
  xdb 放进镜像（指标名、表名、产品黑话入词典，避免"营业收入口径"被切碎）。
- 逐行 `search_config`（中文 `chinese`，英文 `simple/english`），触发器对缺失配置自动回退 `simple`。
- **备选（无需编译 xdb）**：在 `chinese` 配置上叠加 PG 内置 `synonym` 词典做"别名归一"（如 `成交额→GMV`），
  适合纯 SQL 维护的业务词典，代价是需将 .syn 文件放入 tsearch_data。

---

## 8. 精排评估与反馈闭环

### 8.1 离线评测集
- 来源：agent 会话/查询日志 + 人工标注（query → 相关 asset，正负例）。
- 指标：**Recall@k、MRR、nDCG@5/10**，并对比 **召回后（RRF）vs 精排后** 的指标提升。
- 工具：`corvid eval --evalset evalsets/demo.jsonl`（`src/corvid_retrieval/eval/`，纯函数指标 + DB runner）。

> **实测（bge-m3 + zhparser + bge-reranker，见 `evalsets/RESULTS.md`）**：
> dense/sparse recall@5=1.0；keyword 0.167→0.333（zhparser 生效后 +100%）；hybrid_rerank 1.0/1.0。
> 精排价值实证：RRF 有 1 条 query 误排（各渠道占比→usage_guide），精排修正为 sql:channel_share。

### 8.2 反馈闭环
- `search_query_log` 记录每次检索的返回 + agent 实际采用（clicked_id）+ 人工反馈。
- 定期：低分但被采用 / 高分但被弃用的样本 → 修正 body 拼接、权重、词典。

### 8.3 性能基准（目标）
| 环节 | 目标 |
|---|---|
| 三路召回（各 top-20） | P99 < 20ms（<1M 数据单机） |
| RRF + 过滤 | < 5ms |
| 精排 20→5 | P99 < 30ms（GPU/CPU batch） |
| 端到端 | P99 < 60ms |

---

## 9. 运维与生产化

- **开发**：`docker compose up`（pgvector 镜像，内置扩展）。
- **生产**：托管 RDS（pgvector 内置）+ 应用只读副本；`CREATE INDEX CONCURRENTLY` 建索引；`maintenance_work_mem` 调优（HNSW 构建）。
- **监控**：`pg_stat_statements` + PgHero；向量/索引尺寸用 `pg_size_pretty`；召回率对比（`enable_indexscan=off` 精确扫描对照）。
- **升级**：embedding 模型升级双表灰度；ParadeDB 引入需 license 评审。
- **多租户**：`tenant_id` 前缀过滤 + 可选按租户分区；<1M 不必分表。

---

## 10. Trade-off 总结（决策备忘）

| 决策点 | 选择 | 放弃 | 何时反转 |
|---|---|---|---|
| 统一索引 | 单表多态 `semantic_assets` | 分类型表 | 类型差异大到共享列无意义时 |
| 向量 | pgvector HNSW | 独立向量库 / ParadeDB SPANN | >10M 或过滤比例 >20% 且性能不达标 |
| 关键词 | 原生 tsvector+zhparser | 直接上 ParadeDB BM25 | 检索质量不达标且接受 AGPL/商业授权 |
| 融合 | Python 侧 RRF | SQL 侧 RRF | DB-only 部署 |
| 精排 | 应用层 cross-encoder | PG 内精排（pgml） | 延迟敏感 + 简单启发式够用 |
| embedding | bge-m3 本地 | API | 无 GPU 且延迟敏感 → API；有网络合规限制 → 本地 |

---

## 11. 路线图

- **M0（当前骨架）**：schema + 索引 + RRF + 三路召回 + demo 种子数据 + CLI（init/ingest/search/eval）。
- **M1 可用**：接入真实 bge-m3 + reranker；zhparser 镜像；业务词典。
- **M2 评估**：评测集 + 指标 + 权重调优；query_log 反馈闭环。
- **M3 生产**：托管 RDS、监控、灰度、可选 ParadeDB BM25 升级评审。

---

## 12. 风险与对策

| 风险 | 对策 |
|---|---|
| "真 BM25" 执念引入 AGPL | 分层设计：先 tsvector，质量不达标再评估商业化/开源授权 |
| 中文分词质量拖累关键词路 | 自定义业务词典 + 中英混合 config + sparse 路兜底 |
| bge-m3 单机 embedding 延迟 | 预计算 + 批处理；语义层增量小，缓存 embedding |
| HNSW 过滤后 recall 掉 | 迭代扫描（`hnsw.iterative_scan`）；`asset_type` 过滤多时用分区/部分索引 |
| reranker 模型漂移 | 定期离线 eval，比对精排前后指标 |
