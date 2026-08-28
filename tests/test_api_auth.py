"""P0 工程化测试：API 鉴权（无需 DB）。"""

import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(monkeypatch):
    from corvid_retrieval import api

    monkeypatch.setenv("API_KEYS", "test-key-1,test-key-2")
    from corvid_retrieval.config import get_settings

    get_settings.cache_clear()
    with TestClient(api.app) as c:
        yield c
    get_settings.cache_clear()


def test_search_requires_key(client):
    r = client.post("/v1/search", json={"query": "x"})
    assert r.status_code == 401


def test_search_with_bearer_key(client):
    r = client.post(
        "/v1/search",
        json={"query": "x"},
        headers={"Authorization": "Bearer test-key-1"},
    )
    # 鉴权通过后应进入业务（此处无 DB 连接则 500，但不应是 401）
    assert r.status_code != 401


def test_search_with_x_api_key(client):
    r = client.post(
        "/v1/search", json={"query": "x"}, headers={"X-API-Key": "test-key-2"}
    )
    assert r.status_code != 401


def test_healthz_open(client):
    assert client.get("/healthz").status_code == 200


def test_dev_mode_no_auth(monkeypatch):
    monkeypatch.setenv("API_KEYS", "")
    from corvid_retrieval.config import get_settings

    get_settings.cache_clear()
    from corvid_retrieval import api

    with TestClient(api.app) as c:
        r = c.post("/v1/search", json={"query": "x"})
        assert r.status_code != 401  # 开发模式放行（进入业务逻辑）
    get_settings.cache_clear()
