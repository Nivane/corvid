from __future__ import annotations

import json

import click

from .config import ASSET_TYPES
from .db import apply_migrations, connect, init_extensions
from .service import search


@click.group()
def cli() -> None:
    """corvid —— 基于 PostgreSQL 的语义层混合检索引擎。"""


@cli.command()
@click.option("--migrations", default="migrations", help="SQL 迁移目录")
def init(migrations: str) -> None:
    """初始化数据库：扩展 + schema 迁移。"""
    conn = connect()
    init_extensions(conn)
    apply_migrations(conn, migrations)
    click.echo("database initialized")


@cli.command()
def seed() -> None:
    """写入五类语义层资产演示数据。"""
    from .seed_demo import seed

    n = seed()
    click.echo(f"seeded {n} semantic assets")


@cli.command()
@click.argument("query")
@click.option("--types", help="逗号分隔的资产类型过滤", default=None)
@click.option("--no-rerank", is_flag=True, help="跳过精排")
@click.option("--topk", type=int, default=None, help="最终返回条数")
@click.option("--json", "as_json", is_flag=True, help="输出 JSON")
def search_cmd(query: str, types: str | None, no_rerank: bool, topk: int | None, as_json: bool) -> None:
    """混合检索。示例: corvid search "上周 GMV 多少" --types sql_template,semantic_model"""
    type_list = types.split(",") if types else None
    if type_list:
        bad = [t for t in type_list if t not in ASSET_TYPES]
        if bad:
            raise click.ClickException(f"未知资产类型: {bad}, 可选 {ASSET_TYPES}")
    result = search(query, types=type_list, rerank=not no_rerank, final_top_k=topk)
    if as_json:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
        return
    click.echo(
        f"keyword={result['keyword_engine']} config={','.join(result['config'])} "
        f"branches={result['branch_sizes']} latency={result['latency_ms']}ms"
    )
    for hit in result["hits"]:
        click.echo(
            f"  [{hit['asset_type']}] {hit['title']}  "
            f"rrf={hit['score_rrf']:.4f} score={hit['score']:.4f}"
        )


@cli.command()
@click.option("--evalset", default="evalsets/demo.jsonl", help="JSONL 评测集路径")
@click.option(
    "--methods",
    default="keyword,dense,sparse,hybrid_rrf,hybrid_rerank",
    help="逗号分隔的对比方法",
)
@click.option("--topk", type=int, default=5, help="评测 top-k")
def eval_cmd(evalset: str, methods: str, topk: int) -> None:
    """离线评测：Recall@k / MRR / nDCG，对比 keyword/dense/sparse/RRF/rerank。"""
    from .eval.runner import load_evalset, run

    cases = load_evalset(evalset)
    method_list = tuple(m.strip() for m in methods.split(","))
    report = run(cases, methods=method_list, top_k=topk)
    click.echo(f"评测集: {evalset}  (cases={len(cases)}, top_k={report['top_k']})")
    click.echo(f"{'method':<14} {'recall':>9} {'mrr':>7} {'ndcg':>7}  zero_recall")
    for m, st in report["methods"].items():
        click.echo(
            f"{m:<14} {st['recall']['mean']:>9.3f} {st['mrr']['mean']:>7.3f} "
            f"{st['ndcg']['mean']:>7.3f}  {len(st['zero_recall'])}"
        )


@cli.command()
@click.option("--host", default="0.0.0.0", help="监听地址")
@click.option("--port", default=8000, help="监听端口")
@click.option("--workers", default=1, help="worker 数（模型后端本地 GPU 时建议 1）")
def serve(host: str, port: int, workers: int) -> None:
    """启动 FastAPI 服务（生产部署形态，见 docs/deployment.md）。"""
    import uvicorn

    uvicorn.run("corvid_retrieval.api:app", host=host, port=port, workers=workers)


@cli.command()
def stats() -> None:
    """从 search_query_log 统计线上检索指标。"""
    conn = connect()
    rows = conn.execute(
        """
        SELECT COUNT(*) AS n,
               COUNT(top_hit_id) AS with_hits,
               ROUND(AVG(latency_ms)) AS avg_latency
        FROM search_query_log
        """
    ).fetchone()
    n, with_hits, avg_latency = rows
    click.echo(f"samples={n} with_top_hit={with_hits} avg_latency={avg_latency}ms")


if __name__ == "__main__":
    cli()
