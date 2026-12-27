from __future__ import annotations

from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.orders.models import Order, OrderLine
from tests.constants import PICKUP_SLOT
from tests.helpers import create_order, make_image_bytes, pickup_draft


def _upload(client, admin_headers, product_id, *, filename, fmt, size=(64, 64), **data):
    files = {"file": (filename, make_image_bytes(fmt=fmt, size=size), f"image/{fmt.lower()}")}
    form = {k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in data.items()}
    return client.post(
        f"/api/v1/admin/products/{product_id}/images",
        headers=admin_headers,
        files=files,
        data=form,
    )


def test_new_product_customization_quote_and_immutable_order_snapshots(
    client, guest, admin_headers
):
    created = client.post(
        "/api/v1/admin/products",
        headers=admin_headers,
        json={
            "name": "后端验收定制蛋糕",
            "slug": "snapshot-new-cake",
            "categoryId": "cake",
            "tagline": "定制测试",
            "description": "定制报价与快照测试商品",
            "channels": ["local"],
            "leadTimeDays": 0,
            "skus": [
                {
                    "specLabel": "6 英寸",
                    "code": "SY-SNAP-1",
                    "priceCents": 5000,
                    "maxPerOrder": 2,
                    "fulfillments": ["pickup", "local_delivery"],
                    "isActive": True,
                    "trackInventory": False,
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    product = created.json()
    product_id = product["id"]
    sku_id = product["skus"][0]["id"]

    customizations = [
        {
            "id": "wish",
            "type": "text",
            "label": "祝福语",
            "group": "gift",
            "required": True,
            "maxLength": 10,
            "placeholder": "必填祝福语",
            "defaultValue": "",
        },
        {
            "id": "sauce",
            "type": "choice",
            "label": "酱料",
            "group": "cake",
            "required": False,
            "defaultValue": "none",
            "choices": [
                {"value": "none", "label": "不加", "priceDeltaCents": 0},
                {"value": "extra", "label": "加浓", "priceDeltaCents": 500},
            ],
        },
    ]
    put = client.put(
        f"/api/v1/admin/skus/{sku_id}/customizations",
        headers=admin_headers,
        json=customizations,
    )
    assert put.status_code == 200, put.text

    image1 = _upload(
        client, admin_headers, product_id, filename="cake.png", fmt="PNG", altText="主图一"
    )
    assert image1.status_code == 201, image1.text
    url1 = image1.json()["url"]
    assert image1.json()["isPrimary"] is True
    assert url1.startswith("/media/products/")

    activated = client.patch(
        f"/api/v1/admin/products/{product_id}",
        headers=admin_headers,
        json={"isActive": True},
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["imageUrl"] == url1

    # 为新 SKU 设置日产能（真实容量来自 sku_daily_capacities）
    capacity = client.put(
        "/api/v1/admin/capacities/sku-daily",
        headers=admin_headers,
        json={
            "dateFrom": "2026-06-18",
            "dateTo": "2026-06-19",
            "skuId": sku_id,
            "fulfillment": "pickup",
            "totalQuantity": 20,
        },
    )
    assert capacity.status_code == 200, capacity.text

    draft = pickup_draft(
        slot_id=PICKUP_SLOT,
        sku_id=sku_id,
        quantity=2,
        customizations={"wish": "小满", "sauce": "extra"},
        client_request_id=None,
    )
    quote_resp = client.post("/api/v1/checkout/quote", json=draft)
    assert quote_resp.status_code == 200, quote_resp.text
    quote = quote_resp.json()
    assert quote["eligible"] is True, quote["issues"]
    line = quote["lines"][0]
    assert line["basePriceCents"] == 5000
    assert line["unitPriceCents"] == 5500
    assert line["lineTotalCents"] == 11000
    assert line["imageKey"] == ""
    assert line["imageUrl"] == url1
    assert "祝福语：小满" in line["customSummary"]
    assert "酱料：加浓（+¥5）" in line["customSummary"]
    assert quote["customizationTotalCents"] == 1000
    assert quote["totalCents"] == 11000

    order_draft = {**draft, "clientRequestId": "snap-new-order-1"}
    created_order = create_order(client, guest, order_draft)
    assert created_order.status_code == 201, created_order.text
    order = created_order.json()
    order_no = order["orderNo"]
    order_line = order["items"][0]
    assert order_line["imageKey"] == ""
    assert order_line["imageUrl"] == url1
    assert order_line["basePriceCents"] == 5000
    assert order_line["unitPriceCents"] == 5500
    assert order_line["lineTotalCents"] == 11000
    assert order_line["customSummary"] == ["祝福语：小满", "酱料：加浓（+¥5）"]
    custom_by_id = {c["optionId"]: c for c in order_line["customizations"]}
    assert custom_by_id["wish"]["label"] == "祝福语"
    assert custom_by_id["wish"]["value"] == "小满"
    assert custom_by_id["sauce"]["value"] == "extra"
    assert custom_by_id["sauce"]["displayValue"] == "加浓"
    assert custom_by_id["sauce"]["priceDeltaCents"] == 500

    # 修改价格、整组替换定制模板（移除 wish 并改价差/文案）与切换主图
    price_update = client.patch(
        f"/api/v1/admin/skus/{sku_id}",
        headers=admin_headers,
        json={"priceCents": 6000},
    )
    assert price_update.status_code == 200, price_update.text
    template_update = client.put(
        f"/api/v1/admin/skus/{sku_id}/customizations",
        headers=admin_headers,
        json=[
            {
                "id": "sauce",
                "type": "choice",
                "label": "新酱料",
                "group": "cake",
                "defaultValue": "none",
                "choices": [
                    {"value": "none", "label": "不加", "priceDeltaCents": 0},
                    {"value": "extra", "label": "加倍", "priceDeltaCents": 800},
                ],
            },
            {
                "id": "newopt",
                "type": "text",
                "label": "新备注",
                "group": "note",
                "maxLength": 10,
                "defaultValue": "",
            },
        ],
    )
    assert template_update.status_code == 200, template_update.text
    assert [opt["id"] for opt in template_update.json()] == ["sauce", "newopt"]
    image2 = _upload(
        client,
        admin_headers,
        product_id,
        filename="cake2.jpg",
        fmt="JPEG",
        altText="主图二",
        isPrimary=True,
    )
    assert image2.status_code == 201, image2.text
    url2 = image2.json()["url"]
    assert url2 != url1
    assert image2.json()["isPrimary"] is True

    # 旧订单快照完全不受影响
    old_order = client.get(f"/api/v1/orders/{order_no}", headers=guest["headers"])
    assert old_order.status_code == 200
    old_body = old_order.json()
    assert old_body["items"][0]["basePriceCents"] == 5000
    assert old_body["items"][0]["unitPriceCents"] == 5500
    assert old_body["items"][0]["lineTotalCents"] == 11000
    assert old_body["items"][0]["imageUrl"] == url1
    assert old_body["items"][0]["imageKey"] == ""
    old_custom = {c["optionId"]: c for c in old_body["items"][0]["customizations"]}
    assert old_custom["wish"]["label"] == "祝福语"
    assert old_custom["wish"]["value"] == "小满"
    assert old_custom["sauce"]["label"] == "酱料"
    assert old_custom["sauce"]["displayValue"] == "加浓"
    assert old_custom["sauce"]["priceDeltaCents"] == 500
    assert old_body["amounts"]["itemsSubtotalCents"] == 11000
    assert old_body["amounts"]["customizationTotalCents"] == 1000
    assert old_body["amounts"]["totalCents"] == 11000
    with SessionLocal() as session:
        db_order = session.scalar(select(Order).where(Order.order_no == order_no))
        assert db_order is not None
        db_line = session.scalar(select(OrderLine).where(OrderLine.order_id == db_order.id))
        assert db_line is not None
        assert db_line.image_url == url1
        assert db_line.base_price_cents == 5000
        assert db_line.unit_price_cents == 5500

    # 新 Quote / 新订单立即使用新价格、新定制模板与新主图
    new_draft = pickup_draft(
        slot_id=PICKUP_SLOT,
        sku_id=sku_id,
        quantity=2,
        customizations={"sauce": "extra", "newopt": "少甜"},
        client_request_id=None,
    )
    new_quote = client.post("/api/v1/checkout/quote", json=new_draft)
    assert new_quote.status_code == 200, new_quote.text
    new_quote_body = new_quote.json()
    assert new_quote_body["eligible"] is True, new_quote_body["issues"]
    new_line = new_quote_body["lines"][0]
    assert new_line["basePriceCents"] == 6000
    assert new_line["unitPriceCents"] == 6800
    assert new_line["lineTotalCents"] == 13600
    assert new_line["imageUrl"] == url2
    assert "新酱料：加倍（+¥8）" in new_line["customSummary"]
    assert "新备注：少甜" in new_line["customSummary"]
    assert all(c["optionId"] != "wish" for c in new_line["customizations"])

    new_order_resp = create_order(
        client,
        guest,
        {**new_draft, "clientRequestId": "snap-new-order-2"},
    )
    assert new_order_resp.status_code == 201, new_order_resp.text
    new_order = new_order_resp.json()
    assert new_order["items"][0]["imageUrl"] == url2
    assert new_order["items"][0]["unitPriceCents"] == 6800
    assert new_order["items"][0]["lineTotalCents"] == 13600
    new_custom = {c["optionId"]: c for c in new_order["items"][0]["customizations"]}
    assert set(new_custom) == {"sauce", "newopt"}
    assert new_custom["sauce"]["displayValue"] == "加倍"
    assert new_custom["sauce"]["priceDeltaCents"] == 800
    assert new_custom["newopt"]["value"] == "少甜"

    # 公共详情也显示新主图、新图片列表与新模板
    detail = client.get("/api/v1/products/snapshot-new-cake").json()
    assert detail["imageUrl"] == url2
    assert [img["url"] for img in detail["images"]] == [url1, url2]
    assert [img["isPrimary"] for img in detail["images"]] == [False, True]
    assert [opt["id"] for opt in detail["skus"][0]["customizations"]] == ["sauce", "newopt"]
