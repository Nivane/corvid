# ParadeDB 升级评审：引入"真 BM25"（已决策采纳）

> 目标：在 corvid 现有方案（pgvector + PG 原生 tsvector/zhparser + RRF + 应用层精排）之上，
> 评估并引入 **ParadeDB `pg_search`**（真 BM25 + jieba 中文）的**时机、成本、风险与迁移路径**。

---

## 1. 结论 TL;DR

- **已决策：引入方案 B**——只把关键词路换成 `pg_search` 的 BM25（jieba），向量仍用 pgvector（成熟稳定）。
  `USE_PARADEDB=true` 为默认；pg_search 缺省环境自动回退 tsvector。
- **不推荐 C（全量迁到 `pg_search` 一体化，含其原生 SPANN 向量）**：原生向量仍 beta，且 AGPL 锁定程度最高。
- **前置动作**：AGPL-3.0 社区版需法务评审（网络服务有传染风险），企业版走商业授权；ParadeDB 需自管/专用托管。
- 实测（demo 评测集）：keyword recall 0.333→**0.972**、MRR 0.417→**0.917**，切换价值已验证。

---

## 2. 事实基线（2026-08 核实）

| 项 | 事实 |
|---|---|
| 最新版本 | **v0.25.6**（2026-08-27 发布） |
| 形态 | 单一扩展 **`pg_search`**（BM25 + 向量 + 聚合一体）；`pg_bm25`/`pg_analytics` 已并入，`pg_analytics` 归档 |
| BM25 | 成熟（Tantivy），支持 k1/b 调参、highlight、top-k |
| 中文分词 | **jieba tokenizer** 内置可用（available-tokenizers 列表含 `jieba`） |
| 原生向量 | **beta**（v0.25.0+ 引入，SPANN 索引），官方文档明示 |
| 混合检索 | 原生 RRF 支持（`weight/(k+rank)`），也可与 pgvector 混用 |
| License | 社区版 **AGPL-3.0**；企业版需商业授权 |
| 依赖 | Rust（pgrx）、Tantivy、DataFusion |

---

## 3. 为什么要考虑它：当前方案的短板

| 短板 | 影响 | 触发信号 |
|---|---|---|
| `ts_rank_cd` 不是真 BM25 | 词频/文档长度/稀缺词加权不准，长文本排序次优 | 评测中"词面命中但对排序不满意"的失败样本 > 阈值 |
| 中文分词要自建 zhparser 镜像 | 构建/维护成本，业务词典维护繁琐 | 中文长尾词/专有名词（指标黑话）检索差 |
| FTS 与向量两个索引，过滤组合时性能耦合 | 多条件过滤 + 全文 + 向量同时发生时查询变慢 | P99 检索延迟超标 |
| 无 highlight / 词高亮 | agent 引用来源时展示弱 | 产品要求来源高亮 |

> 注意：**这些短板大多不影响"召回是否正确"，只影响"排序是否更优"**——而排序可由应用层 reranker 兜底。
> 这正是"现在不着急升级"的根本原因：精排已把排序质量的大部分拿走，BM25 的增量收益被稀释。

---

## 4. 三档方案与决策矩阵

| | A. 现状（推荐维持） | B. 仅换 BM25 路（推荐升级路径） | C. 一体化迁移 |
|---|---|---|---|
| 组成 | pgvector + tsvector/zhparser | pgvector(向量不变) + `pg_search` 仅 BM25/jieba | `pg_search` BM25 + SPANN 向量 + 原生 hybrid |
| license | 无约束 | AGPL-3.0 社区 / 商业授权 | 同左，且锁定更深 |
| 中文质量 | 中（依赖词典） | **高（jieba）** | 高 |
| 向量稳定性 | 高（生产默认） | 高 | **beta** |
| 运维 | 托管 RDS 全兼容 | 需自管/专用托管 ParadeDB | 同左 |
| 迁移工作量 | 0 | 小（见 §6） | 大（向量层重灌 + 业务改造） |
| 推荐度 | **现在** | 触发后 | 不推荐现阶段 |

---

## 5. License 与部署评估（升级前必须完成）

- **AGPL-3.0 传染性**：若以网络服务形式对外提供（含嵌入 agent 的 SaaS），AGPL 要求开源派生作品；
  内部使用/自部署通常风险可控，但**必须法务评审**。企业版（商业授权）可规避。
- **部署选项现状**：ParadeDB 官方镜像/Helm/云托管；国内主流托管 RDS（阿里/腾讯/华为）**不默认提供** `pg_search`，
  需自管（K8s/自建）或评估专用托管。这带来额外运维成本。
- **建议决策流程**：法务确认 AGPL 可接受 → 自管能力评估 → A/B 验证（§7）达标 → 切换 B。

---

## 6. 迁移路径（A → B 的工作量与改动）

数据模型**不变**：`semantic_assets` 保留 `dense_embedding`/`sparse_embedding`（pgvector）与 `body_tsv`（原生 FTS 兜底）。
迁移 `004_paradedb_bm25.sql`（`corvid init` 自动应用，仅 pg_search 可用时生效）新增 BM25 索引：

```sql
CREATE INDEX idx_semantic_assets_bm25 ON semantic_assets
    USING paradedb (id, (title::pdb.jieba), (body::pdb.jieba))
    WITH (key_field = 'id');
```

代码改动（最小，**已实现**）：
- `retrieval/keyword.py`：新增 `keyword_branch_bm25`（`body ||| query ORDER BY pdb.score(id)`，pdb.jieba 分词）；
  `keyword_branch(..., use_bm25=True)` 自动路由。
- `USE_PARADEDB=true` 且 pg_search 可用时自动走 BM25，RRF/精排/embedding 全不动；
  无 ParadeDB 环境自动回退 tsvector 路（`keyword_engine` 字段可见当前引擎）。
- 迁移 `004_paradedb_bm25.sql` 由 `corvid init` 自动应用（guard 检查 pg_search，缺省跳过）。

启用步骤：`docker compose --profile paradedb up -d paradedb`（5434）→ `corvid init` → `corvid seed` → `.env` 设 `USE_PARADEDB=true` → `corvid eval` / `corvid search`。

---

## 7. 验证计划（A/B 对比，切换前置条件）

用同一评测集（`evalsets/*.jsonl`）跑 `corvid eval`，对比：

| 对比项 | 方法 |
|---|---|
| tsvector vs pg_search BM25 | keyword 路单独对比 Recall@k/MRR/nDCG |
| 三路 vs 三路(BM25) | hybrid_rrf 与 hybrid_rrf(bm25) 对比 |
| 精排后 | hybrid_rerank 对比（验证 BM25 增量是否被 reranker 覆盖） |

**切换门槛建议**：BM25 关键词路 MRR 提升 ≥ 15%，且精排后端到端 nDCG 提升 ≥ 5%，才值得引入。
若精排后提升 < 5%，说明 reranker 已兜住排序质量，继续维持 A。

**✅ 已实测（demo 评测集 12 条，见 `evalsets/RESULTS.md`）——门槛远超**：

| 指标 | zhparser+tsvector | ParadeDB BM25 | 提升 |
|---|---|---|---|
| keyword recall@5 | 0.333 | **0.972** | +190% |
| keyword MRR | 0.417 | **0.917** | +120% |
| keyword zero_recall | 7/12 | **0/12** | - |
| hybrid_rrf MRR | 0.875 | **1.000** | +14% |

---

## 8. 建议

1. **当前**：BM25 路径已在 demo 数据上验证达标，可在**真实评测集复测通过后切 B**（`.env USE_PARADEDB=true`，`keyword_engine` 可见引擎，可随时回退）。
2. **切换前置**：法务评审 AGPL-3.0 / 商业授权 → 自管或专用托管 ParadeDB → 用真实 agent 查询日志建评测集复测。
3. **持续监控**：每轮语义层扩容后重跑 `corvid eval`；注意 BM25 对长文本/高词频文档的排序特性，必要时调 `k1/b`。
4. **并行跟踪**：每年复核 C 方案（ParadeDB 原生向量/SPANN 是否转正、license 与托管生态是否改善）。
