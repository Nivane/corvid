import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_DB_TESTS") != "1",
    reason="需要数据库: 设置 RUN_DB_TESTS=1 并启动 docker compose",
)


def test_upsert_and_search():
    from corvid_retrieval.db import apply_migrations, connect, init_extensions
    from corvid_retrieval.ingest import Asset, upsert_assets
    from corvid_retrieval.service import search

    conn = connect()
    init_extensions(conn)
    apply_migrations(conn)

    assets = [
        Asset(
            asset_type="semantic_model",
            asset_key="metric:test_gmv",
            title="GMV 成交总额",
            body="GMV 成交总额 指标 已支付订单金额",
            payload={"metric": "gmv"},
            tags=["指标"],
            search_config="chinese",
        ),
        Asset(
            asset_type="sql_template",
            asset_key="sql:test",
            title="GMV 查询模板",
            body="SELECT SUM(order_amount) FROM dwd_order_detail WHERE pay_status=1",
            tags=["sql"],
            search_config="simple",
        ),
    ]
    upsert_assets(assets, conn=conn, tenant="smoke")

    result = search("GMV 成交总额 多少", conn=conn, tenant="smoke")

    assert result["hits"], "混合检索应返回结果（dense/sparse 兜底）"
    assert set(result["branch_sizes"]) == {"keyword", "dense", "sparse"}
    for hit in result["hits"]:
        assert {"id", "asset_type", "title", "score"} <= set(hit)
        assert hit["asset_type"] in ("semantic_model", "sql_template")

    row = conn.execute(
        "SELECT dense_embedding, sparse_embedding FROM semantic_assets "
        "WHERE asset_key = 'metric:test_gmv'"
    ).fetchone()
    assert row is not None and row[0] is not None and row[1] is not None

    conn.execute(
        "DELETE FROM semantic_assets WHERE tenant_id = 'smoke'"
    )
