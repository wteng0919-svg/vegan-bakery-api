from __future__ import annotations

from sqlalchemy import event

from app.core.db import SessionLocal, engine
from app.modules.catalog import service as catalog_service


def test_products_filtered_by_channel_and_category(client):
    local = client.get("/api/v1/products", params={"channel": "local"})
    assert local.status_code == 200
    local_data = local.json()
    assert [p["slug"] for p in local_data] == [
        "berry-good-times",
        "forest-cocoa",
        "lemon-cloud",
    ]
    assert all("local" in p["channels"] for p in local_data)
    for product in local_data:
        assert product["skus"]
        for sku in product["skus"]:
            assert set(sku["fulfillments"]) <= {"pickup", "local_delivery"}

    express = client.get("/api/v1/products", params={"channel": "express"})
    assert express.status_code == 200
    express_data = express.json()
    assert [p["slug"] for p in express_data] == ["cocoa-banana-loaf"]
    assert express_data[0]["skus"][0]["id"] == "loaf-whole"
    assert express_data[0]["skus"][0]["fulfillments"] == ["express"]

    cakes_local = client.get(
        "/api/v1/products", params={"channel": "local", "category": "cake"}
    ).json()
    assert [p["slug"] for p in cakes_local] == ["berry-good-times", "forest-cocoa"]

    cakes_express = client.get(
        "/api/v1/products", params={"channel": "express", "category": "cake"}
    ).json()
    assert cakes_express == []

    dessert_local = client.get(
        "/api/v1/products", params={"channel": "local", "category": "dessert"}
    ).json()
    assert [p["slug"] for p in dessert_local] == ["lemon-cloud"]

    bakery_express = client.get(
        "/api/v1/products", params={"channel": "express", "category": "bakery"}
    ).json()
    assert [p["slug"] for p in bakery_express] == ["cocoa-banana-loaf"]


def test_catalog_invalid_query_params_return_unified_error(client):
    bad_channel = client.get("/api/v1/products", params={"channel": "mars"})
    assert bad_channel.status_code == 422
    body = bad_channel.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert body["field"] == "channel"
    assert set(body) == {"code", "message", "field", "details"}

    bad_category = client.get(
        "/api/v1/products", params={"channel": "local", "category": "unknown"}
    )
    assert bad_category.status_code == 422
    assert bad_category.json()["code"] == "VALIDATION_ERROR"
    assert bad_category.json()["field"] == "category"


def test_product_detail_camel_case_contract_and_not_found(client):
    response = client.get("/api/v1/products/berry-good-times")
    assert response.status_code == 200
    product = response.json()
    assert product["id"] == "p-berry"
    assert product["category"] == "cake"
    assert product["leadTimeDays"] == 2
    assert product["imageKey"] == "berry"
    assert product["channels"] == ["local"]
    assert "demoNote" in product
    sku = product["skus"][0]
    assert sku["id"] == "berry-6in"
    assert sku["priceCents"] == 23800
    assert sku["maxPerOrder"] == 2
    assert sku["specLabel"]
    options = {opt["id"]: opt for opt in sku["customizations"]}
    assert options["plaque"]["type"] == "text"
    assert options["plaque"]["maxLength"] == 12
    assert "choices" not in options["plaque"]  # 文本项不返回 choices
    assert options["candles"]["type"] == "choice"
    assert options["candles"]["defaultValue"] == "classic"
    star = next(c for c in options["candles"]["choices"] if c["value"] == "star")
    assert star["priceDeltaCents"] == 300
    assert star["hint"] == "价差 +¥3"

    missing = client.get("/api/v1/products/no-such-cake")
    assert missing.status_code == 404
    error = missing.json()
    assert error == {
        "code": "NOT_FOUND",
        "message": "没有找到这款烘焙，它可能已经下架或链接有误",
        "field": "slug",
        "details": {},
    }

    categories = client.get("/api/v1/categories").json()
    assert [c["value"] for c in categories] == ["cake", "dessert", "bakery"]


def test_product_list_query_count_is_bounded(client):
    """列表查询使用 selectinload，语句数固定、不随商品数量增长（避免 N+1）。"""
    with SessionLocal() as session:
        statements: list[str] = []

        def _counter(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", _counter)
        try:
            products = catalog_service.list_products(session, "local", "all")
        finally:
            event.remove(engine, "before_cursor_execute", _counter)
    assert len(products) == 3
    assert len(statements) <= 8, f"unexpected number of queries: {len(statements)}"
