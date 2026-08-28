# 离线评测结果

> 命令：`corvid eval --evalset evalsets/demo.jsonl`
> 环境：pgvector/pgvector:pg18 镜像 + bge-m3（dense+sparse）+ bge-reranker-v2-m3（应用层精排）
> 评测集：12 条 query，覆盖 5 类语义层资产（见 `evalsets/demo.jsonl`）

## 基线：bge-m3 真实向量（zhparser 前，中文 keyword 路为 simple 兜底）

| method | recall@5 | MRR | nDCG@5 | zero_recall |
|---|---|---|---|---|
| keyword | 0.167 | 0.250 | 0.186 | 9 / 12 |
| dense | **1.000** | **1.000** | 0.980 | 0 |
| sparse | **1.000** | **1.000** | 0.973 | 0 |
| hybrid_rrf | 1.000 | 0.958 | 0.962 | 0 |
| hybrid_rerank | **1.000** | **1.000** | 0.968 | 0 |

**结论（当前语义层 18 条资产的规模）**：
1. bge-m3 的 dense 单路已 recall@5=1.0、MRR=1.0 —— 小规模语义层下语义检索是主力。
2. **keyword 是明确短板**：中文查询在无 zhparser 时基本召回为 0（`simple` 分词对中文无效）。
3. **精排有价值**：`hybrid_rrf` 有 1 条 query（"各渠道占比"）把 `doc:usage_guide:chunk1` 误排第 1，
   精排将其修正为 `sql:channel_share`（MRR 0.958 → 1.000）。

## 关键 query 的 RRF vs 精排排序对比（节选）

| query | hybrid_rrf top1 | hybrid_rerank top1 | 说明 |
|---|---|---|---|
| 各渠道占比 | doc:usage_guide:chunk1 | sql:channel_share | 精排修正 |
| 每天成交额趋势 | metric:gmv | sql:gmv_daily_trend | 精排更贴合"趋势查询"意图 |
| 上周 GMV 是多少 | doc:gmv_rule:chunk1 | doc:gmv_rule:chunk1 | 口径文档合理，metric 次之 |

## 延迟观测（本机 Mac CPU/MPS，非 GPU 生产环境）

- 单次检索端到端 ~14.7s：bge-m3 encode ~2-3s + bge-reranker 对 20 候选 cross-encoder ~10s；
  **PG 三路召回 + RRF 本身为 ms 级**。
- 生产建议：embedding/reranker 走 GPU 或 API（bge-m3/reranker 各自批处理），PG 端不受影响。

## 待补：zhparser 接入后 keyword 路（见任务 1 完成后更新）

## 更新：zhparser + 业务词典接入后（统一 `chinese` 索引所有行）

| method | recall@5 | MRR | nDCG@5 | zero_recall | vs 基线 |
|---|---|---|---|---|---|
| keyword | **0.333** | **0.417** | **0.352** | 7 / 12 | recall 0.167→0.333（+100%） |
| dense | 1.000 | 1.000 | 0.980 | 0 | - |
| sparse | 1.000 | 1.000 | 0.973 | 0 | - |
| hybrid_rrf | 1.000 | 0.875 | 0.909 | 0 | - |
| hybrid_rerank | 1.000 | 1.000 | 0.968 | 0 | - |

**关键改动**：
1. 业务词典 `db/dicts/biz_terms.txt` 经 `scws-gen-dict` 编译进镜像 tsearch_data；
   `zhparser.extra_dicts` 需用**相对 tsearch_data 的文件名**（zhparser 源码按 `share/tsearch_data/<值>` 解析，且是启动时参数，会话内 SET 无效）。
2. **统一用 `chinese` 配置索引所有行**（不再按资产混用 simple/chinese）——zhparser 对中英混合/SQL 均能正确分词（`SELECT/channel_name/dwd_order_detail` 等英文 token 保留），一个 GIN 索引即可；无 zhparser 环境由触发器回退 `simple`。

**剩余 keyword 失败的原因（真实 trade-off）**：
- 分词粒度错位：业务词典把"渠道占比"并成整词，但正文写作"各渠道 GMV 占比"（不连续），查询整词匹配不到正文切分。
- 生产中缓解：正文写作遵循业务词典写法 / 词典只收"正文会连续出现"的词 / 叠加 synonym 词典做归一 / 依赖 dense+sparse 兜底（本项目 recall 已到 1.0）。
- 结论：keyword 路是"精确词面"的辅助，**排序/召回的担子主要在 dense/sparse + reranker**，与设计预期一致。

## 更新：ParadeDB 真 BM25（方案 B，可切换）接入后

同一评测集，`USE_PARADEDB=true` + `paradedb/paradedb:latest`（pg_search v0.25.x，`pdb.jieba` 分词）：

| method | recall@5 | MRR | nDCG@5 | zero_recall | vs zhparser-tsvector |
|---|---|---|---|---|---|
| keyword | **0.972** | **0.917** | **0.899** | **0 / 12** | 0.333→0.972（+190%） |
| dense | 1.000 | 1.000 | 0.980 | 0 | - |
| sparse | 1.000 | 1.000 | 0.973 | 0 | - |
| hybrid_rrf | **1.000** | **1.000** | **0.968** | 0 | MRR 0.875→1.0 |
| hybrid_rerank | 1.000 | 1.000 | 0.968 | 0 | - |

**结论**：真 BM25（Tantivy）+ jieba 分词解决了 tsvector/zhparser 的两大短板——
中文短语查询召回（"复购率""热销商品""各渠道占比"均命中）与 BM25 打分排序。keyword 从"辅助"升级为可用主力。
代价：AGPL-3.0 license 与 ParadeDB 自管（见 `docs/paradedb-evaluation.md`）。

**切换机制（已验证）**：`keyword_engine` 字段显示当前引擎（`paradedb_bm25` / `tsvector`）；
`.env` `USE_PARADEDB=true` 开启，pg_search 缺省时自动回退 tsvector，可随时 A/B。
