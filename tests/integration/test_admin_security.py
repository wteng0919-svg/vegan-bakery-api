from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.core.db import SessionLocal, get_db
from app.main import app as fastapi_app
from app.modules.inventory_or_capacity.models import SlotCapacity
from app.modules.orders.models import Order, OrderEvent
from app.modules.payments.models import Payment
from tests.constants import EXPRESS_SLOT, PICKUP_SLOT, PICKUP_SLOT_ALT
from tests.helpers import create_order, express_draft, pickup_draft


def test_admin_login_and_cross_token_boundaries(client, guest):
    settings = get_settings()
    wrong = client.post(
        "/api/v1/admin/auth/login",
        json={"username": settings.admin_bootstrap_username, "password": "wrong-password"},
    )
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "UNAUTHORIZED"

    no_token = client.get("/api/v1/admin/orders")
    assert no_token.status_code == 401
    assert no_token.json()["code"] == "UNAUTHORIZED"

    guest_on_admin = client.get("/api/v1/admin/orders", headers=guest["headers"])
    assert guest_on_admin.status_code == 401
    assert guest_on_admin.json()["code"] == "UNAUTHORIZED"

    login = client.post(
        "/api/v1/admin/auth/login",
        json={
            "username": settings.admin_bootstrap_username,
            "password": settings.admin_bootstrap_password,
        },
    )
    assert login.status_code == 200, login.text
    data = login.json()
    assert data["tokenType"] == "Bearer"
    assert data["expiresAt"].endswith("Z")
    assert data["admin"]["username"] == settings.admin_bootstrap_username
    assert data["admin"]["role"] == "admin"
    assert "password" not in login.text.lower().replace("password_hash", "")
    headers = {"Authorization": f"Bearer {data['token']}"}

    admin_on_customer = client.get("/api/v1/orders", headers=headers)
    assert admin_on_customer.status_code == 401
    assert admin_on_customer.json()["code"] == "UNAUTHORIZED"

    me = client.get("/api/v1/admin/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["username"] == settings.admin_bootstrap_username


def test_admin_catalog_updates_do_not_rewrite_order_snapshots(client, guest, admin_headers):
    created = create_order(
        client,
        guest,
        pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=1,
            customizations={"plaque": "小满", "candles": "classic"},
            client_request_id="snapshot-order-1",
        ),
    )
    assert created.status_code == 201, created.text
    order_no = created.json()["orderNo"]
    assert created.json()["amounts"]["totalCents"] == 23800

    sku_update = client.patch(
        "/api/v1/admin/skus/berry-6in",
        headers=admin_headers,
        json={"priceCents": 29900, "maxPerOrder": 3},
    )
    assert sku_update.status_code == 200, sku_update.text
    assert sku_update.json()["skus"][0]["priceCents"] == 29900
    assert sku_update.json()["skus"][0]["maxPerOrder"] == 3
    assert sku_update.json()["skus"][0]["isActive"] is True

    product_update = client.patch(
        "/api/v1/admin/products/p-berry",
        headers=admin_headers,
        json={"name": "莓好时光·新", "storage": "0–4℃ 冷藏"},
    )
    assert product_update.status_code == 200, product_update.text
    assert product_update.json()["name"] == "莓好时光·新"
    assert product_update.json()["leadTimeDays"] == 2

    detail = client.get("/api/v1/products/berry-good-times").json()
    assert detail["name"] == "莓好时光·新"
    assert detail["skus"][0]["priceCents"] == 29900

    quote = client.post(
        "/api/v1/checkout/quote",
        json=pickup_draft(slot_id=PICKUP_SLOT, client_request_id=None),
    ).json()
    assert quote["lines"][0]["basePriceCents"] == 29900
    assert quote["lines"][0]["unitPriceCents"] == 29900
    assert quote["discountCents"] == 2000
    assert quote["totalCents"] == 27900

    # 历史订单快照保持不变
    old_order = client.get(f"/api/v1/orders/{order_no}", headers=guest["headers"]).json()
    assert old_order["items"][0]["productName"] == "莓好时光"
    assert old_order["items"][0]["basePriceCents"] == 23800
    assert old_order["items"][0]["unitPriceCents"] == 23800
    assert old_order["items"][0]["lineTotalCents"] == 23800
    assert any(c["optionId"] == "plaque" and c["value"] == "小满" for c in old_order["items"][0]["customizations"])
    assert old_order["amounts"]["totalCents"] == 23800

    # 新订单使用更新后的价格
    new_order = create_order(
        client,
        guest,
        pickup_draft(slot_id=PICKUP_SLOT, client_request_id="snapshot-order-2"),
    )
    assert new_order.status_code == 201, new_order.text
    assert new_order.json()["items"][0]["productName"] == "莓好时光·新"
    assert new_order.json()["items"][0]["basePriceCents"] == 29900
    assert new_order.json()["amounts"]["totalCents"] == 27900

    # 下架商品 / SKU 后顾客端不可见、不可购买，后台仍可见
    offline = client.patch(
        "/api/v1/admin/products/p-berry",
        headers=admin_headers,
        json={"isActive": False},
    )
    assert offline.status_code == 200
    assert offline.json()["isActive"] is False
    slugs = [p["slug"] for p in client.get("/api/v1/products", params={"channel": "local"}).json()]
    assert "berry-good-times" not in slugs
    assert client.get("/api/v1/products/berry-good-times").status_code == 404
    quote_offline = client.post(
        "/api/v1/checkout/quote",
        json=pickup_draft(slot_id=PICKUP_SLOT, client_request_id=None),
    ).json()
    assert quote_offline["issues"][0]["code"] == "ITEM_UNAVAILABLE"

    admin_products = client.get("/api/v1/admin/products", headers=admin_headers).json()
    berry_admin = next(p for p in admin_products if p["id"] == "p-berry")
    assert berry_admin["isActive"] is False
    assert berry_admin["skus"][0]["isActive"] is True

    sku_offline = client.patch(
        "/api/v1/admin/skus/berry-6in",
        headers=admin_headers,
        json={"isActive": False},
    )
    assert sku_offline.status_code == 200
    berry_admin = next(
        p
        for p in client.get("/api/v1/admin/products", headers=admin_headers).json()
        if p["id"] == "p-berry"
    )
    assert berry_admin["skus"][0]["isActive"] is False


def test_admin_capacity_and_inventory_management(client, guest, admin_headers):
    put = client.put(
        "/api/v1/admin/capacities/slots",
        headers=admin_headers,
        json={
            "dateFrom": "2026-06-18",
            "dateTo": "2026-06-18",
            "fulfillment": "pickup",
            "startTime": "14:00",
            "endTime": "15:00",
            "capacity": 2,
        },
    )
    assert put.status_code == 200, put.text
    assert put.json() == {"updated": 1}
    listed = client.get(
        "/api/v1/admin/capacities/slots",
        headers=admin_headers,
        params={
            "dateFrom": "2026-06-18",
            "dateTo": "2026-06-18",
            "fulfillment": "pickup",
        },
    )
    assert listed.status_code == 200
    row = next(r for r in listed.json() if r["startTime"] == "14:00")
    assert row["capacity"] == 2 and row["reservedQuantity"] == 0

    order = create_order(
        client,
        guest,
        pickup_draft(slot_id=PICKUP_SLOT_ALT, quantity=2, client_request_id="cap-order-1"),
    )
    assert order.status_code == 201, order.text
    order_no = order.json()["orderNo"]

    shrink = client.put(
        "/api/v1/admin/capacities/slots",
        headers=admin_headers,
        json={
            "dateFrom": "2026-06-18",
            "dateTo": "2026-06-18",
            "fulfillment": "pickup",
            "startTime": "14:00",
            "endTime": "15:00",
            "capacity": 1,
        },
    )
    assert shrink.status_code == 422
    assert shrink.json()["code"] == "VALIDATION_ERROR"
    assert shrink.json()["field"] == "capacity"

    closed = client.put(
        "/api/v1/admin/capacities/slots",
        headers=admin_headers,
        json={
            "dateFrom": "2026-06-18",
            "dateTo": "2026-06-18",
            "fulfillment": "pickup",
            "startTime": "14:00",
            "endTime": "15:00",
            "capacity": 3,
            "isClosed": True,
            "reason": "设备维护",
        },
    )
    assert closed.status_code == 200
    slots = client.get(
        "/api/v1/availability/slots",
        params={
            "fulfillment": "pickup",
            "skuIds": "berry-6in",
            "from": "2026-06-18",
            "to": "2026-06-18",
        },
    ).json()
    closed_slot = next(s for s in slots if s["id"] == PICKUP_SLOT_ALT)
    assert closed_slot["status"] == "closed"
    assert closed_slot["reason"] == "设备维护"
    assert closed_slot["remaining"] == 0

    reopened = client.put(
        "/api/v1/admin/capacities/slots",
        headers=admin_headers,
        json={
            "dateFrom": "2026-06-18",
            "dateTo": "2026-06-18",
            "fulfillment": "pickup",
            "startTime": "14:00",
            "endTime": "15:00",
            "capacity": 3,
            "isClosed": False,
        },
    )
    assert reopened.status_code == 200
    slots = client.get(
        "/api/v1/availability/slots",
        params={
            "fulfillment": "pickup",
            "skuIds": "berry-6in",
            "from": "2026-06-18",
            "to": "2026-06-18",
        },
    ).json()
    reopened_slot = next(s for s in slots if s["id"] == PICKUP_SLOT_ALT)
    assert reopened_slot["status"] == "open"
    assert reopened_slot["remaining"] == 1

    # SKU 日产能：不支持履约方式被拒绝，支持时生效
    bad_daily = client.put(
        "/api/v1/admin/capacities/sku-daily",
        headers=admin_headers,
        json={
            "dateFrom": "2026-06-19",
            "dateTo": "2026-06-19",
            "skuId": "loaf-whole",
            "fulfillment": "pickup",
            "totalQuantity": 5,
        },
    )
    assert bad_daily.status_code == 422
    assert bad_daily.json()["code"] == "VALIDATION_ERROR"
    assert bad_daily.json()["field"] == "fulfillment"

    good_daily = client.put(
        "/api/v1/admin/capacities/sku-daily",
        headers=admin_headers,
        json={
            "dateFrom": "2026-06-19",
            "dateTo": "2026-06-19",
            "skuId": "loaf-whole",
            "fulfillment": "express",
            "totalQuantity": 3,
        },
    )
    assert good_daily.status_code == 200
    assert good_daily.json() == {"updated": 1}
    daily_list = client.get(
        "/api/v1/admin/capacities/sku-daily",
        headers=admin_headers,
        params={"dateFrom": "2026-06-19", "dateTo": "2026-06-19", "skuId": "loaf-whole"},
    ).json()
    assert len(daily_list) == 1
    assert daily_list[0]["totalQuantity"] == 3

    # 库存管理
    inventory = client.get("/api/v1/admin/inventory/loaf-whole", headers=admin_headers)
    assert inventory.status_code == 200
    assert inventory.json()["stockQuantity"] == 50
    update_stock = client.put(
        "/api/v1/admin/inventory/loaf-whole",
        headers=admin_headers,
        json={"stockQuantity": 10},
    )
    assert update_stock.status_code == 200
    assert update_stock.json()["stockQuantity"] == 10

    express_order = create_order(
        client, guest, express_draft(slot_id=EXPRESS_SLOT, client_request_id="inv-order-1")
    )
    assert express_order.status_code == 201, express_order.text
    inv = client.get("/api/v1/admin/inventory/loaf-whole", headers=admin_headers).json()
    assert inv == {"skuId": "loaf-whole", "stockQuantity": 10, "reservedQuantity": 1, "soldQuantity": 0}

    too_low = client.put(
        "/api/v1/admin/inventory/loaf-whole",
        headers=admin_headers,
        json={"stockQuantity": 0},
    )
    assert too_low.status_code == 422
    assert too_low.json()["field"] == "stockQuantity"
    at_reserved = client.put(
        "/api/v1/admin/inventory/loaf-whole",
        headers=admin_headers,
        json={"stockQuantity": 1},
    )
    assert at_reserved.status_code == 200

    express_slots = client.get(
        "/api/v1/availability/slots",
        params={
            "fulfillment": "express",
            "skuIds": "loaf-whole",
            "from": "2026-06-18",
            "to": "2026-06-18",
        },
    ).json()
    assert express_slots[0]["status"] == "full"
    quote_full = client.post(
        "/api/v1/checkout/quote",
        json=express_draft(slot_id=EXPRESS_SLOT, client_request_id=None),
    ).json()
    assert quote_full["issues"][0]["code"] == "SLOT_UNAVAILABLE"
    assert quote_full["issues"][0]["message"] == "所选时段已约满，请选择其他时段"

    raised = client.put(
        "/api/v1/admin/inventory/loaf-whole",
        headers=admin_headers,
        json={"stockQuantity": 5},
    )
    assert raised.status_code == 200
    express_slots = client.get(
        "/api/v1/availability/slots",
        params={
            "fulfillment": "express",
            "skuIds": "loaf-whole",
            "from": "2026-06-18",
            "to": "2026-06-18",
        },
    ).json()
    assert express_slots[0]["remaining"] == 4

    # 取消订单后库存预占恢复
    cancel = client.post(
        f"/api/v1/orders/{express_order.json()['orderNo']}/cancel", headers=guest["headers"]
    )
    assert cancel.status_code == 200
    inv_after = client.get("/api/v1/admin/inventory/loaf-whole", headers=admin_headers).json()
    assert inv_after["reservedQuantity"] == 0


def test_admin_order_transitions_and_tracking(client, guest, admin_headers):
    unpaid = create_order(
        client, guest, pickup_draft(slot_id=PICKUP_SLOT, client_request_id="trans-unpaid")
    )
    assert unpaid.status_code == 201
    unpaid_no = unpaid.json()["orderNo"]
    blocked = client.post(
        f"/api/v1/admin/orders/{unpaid_no}/transition",
        headers=admin_headers,
        json={"field": "productionStatus", "to": "in_progress"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "INVALID_TRANSITION"

    paid = create_order(
        client, guest, pickup_draft(slot_id=PICKUP_SLOT_ALT, client_request_id="trans-paid")
    )
    assert paid.status_code == 201, paid.text
    order_no = paid.json()["orderNo"]
    assert client.post(f"/api/v1/orders/{order_no}/demo-pay", headers=guest["headers"]).status_code == 200

    # 顾客不能调用后台流转接口
    as_guest = client.post(
        f"/api/v1/admin/orders/{order_no}/transition",
        headers=guest["headers"],
        json={"field": "productionStatus", "to": "in_progress"},
    )
    assert as_guest.status_code == 401

    step1 = client.post(
        f"/api/v1/admin/orders/{order_no}/transition",
        headers=admin_headers,
        json={"field": "productionStatus", "to": "in_progress", "note": "开始制作"},
    )
    assert step1.status_code == 200, step1.text
    assert step1.json()["productionStatus"] == "in_progress"
    assert step1.json()["fulfillmentStatus"] == "unfulfilled"

    step2 = client.post(
        f"/api/v1/admin/orders/{order_no}/transition",
        headers=admin_headers,
        json={"field": "productionStatus", "to": "ready"},
    )
    assert step2.status_code == 200
    assert step2.json()["productionStatus"] == "ready"

    backwards = client.post(
        f"/api/v1/admin/orders/{order_no}/transition",
        headers=admin_headers,
        json={"field": "productionStatus", "to": "in_progress"},
    )
    assert backwards.status_code == 409
    assert backwards.json()["code"] == "INVALID_TRANSITION"

    bad_field = client.post(
        f"/api/v1/admin/orders/{order_no}/transition",
        headers=admin_headers,
        json={"field": "paymentStatus", "to": "paid"},
    )
    assert bad_field.status_code == 422
    assert bad_field.json()["code"] == "VALIDATION_ERROR"
    assert bad_field.json()["field"] == "field"

    ready = client.post(
        f"/api/v1/admin/orders/{order_no}/transition",
        headers=admin_headers,
        json={"field": "fulfillmentStatus", "to": "ready_for_pickup"},
    )
    assert ready.status_code == 200
    assert ready.json()["fulfillmentStatus"] == "ready_for_pickup"

    wrong_flow = client.post(
        f"/api/v1/admin/orders/{order_no}/transition",
        headers=admin_headers,
        json={"field": "fulfillmentStatus", "to": "shipped"},
    )
    assert wrong_flow.status_code == 409
    assert wrong_flow.json()["code"] == "INVALID_TRANSITION"

    done = client.post(
        f"/api/v1/admin/orders/{order_no}/transition",
        headers=admin_headers,
        json={"field": "fulfillmentStatus", "to": "completed"},
    )
    assert done.status_code == 200
    assert done.json()["fulfillmentStatus"] == "completed"
    assert done.json()["completedAt"].endswith("Z")
    assert done.json()["productionStatus"] == "ready"

    with SessionLocal() as session:
        events = session.scalars(
            select(OrderEvent)
            .join(Order, Order.id == OrderEvent.order_id)
            .where(Order.order_no == order_no)
        ).all()
        types = [event.event_type for event in events]
        assert "order_created" in types
        assert "payment_succeeded" in types
        assert types.count("production_status_changed") == 2
        assert types.count("fulfillment_status_changed") == 2
        assert all(
            event.actor_type == "admin"
            for event in events
            if event.event_type.endswith("_changed")
        )

    # 全国寄送：发货必须填写物流单号
    express = create_order(
        client,
        guest,
        express_draft(slot_id=EXPRESS_SLOT, client_request_id="trans-express"),
    )
    assert express.status_code == 201, express.text
    express_no = express.json()["orderNo"]
    assert client.post(f"/api/v1/orders/{express_no}/demo-pay", headers=guest["headers"]).status_code == 200

    need_tracking = client.post(
        f"/api/v1/admin/orders/{express_no}/transition",
        headers=admin_headers,
        json={"field": "fulfillmentStatus", "to": "shipped"},
    )
    assert need_tracking.status_code == 422
    assert need_tracking.json()["code"] == "VALIDATION_ERROR"
    assert need_tracking.json()["field"] == "trackingNo"

    shipped = client.post(
        f"/api/v1/admin/orders/{express_no}/transition",
        headers=admin_headers,
        json={
            "field": "fulfillmentStatus",
            "to": "shipped",
            "trackingCompany": "顺丰速运",
            "trackingNo": "SF123456789",
        },
    )
    assert shipped.status_code == 200, shipped.text
    shipped_body = shipped.json()
    assert shipped_body["fulfillmentStatus"] == "shipped"
    assert shipped_body["productionStatus"] == "pending"
    assert shipped_body["trackingCompany"] == "顺丰速运"
    assert shipped_body["trackingNo"] == "SF123456789"
    assert shipped_body["shippedAt"].endswith("Z")

    na = client.post(
        f"/api/v1/admin/orders/{express_no}/transition",
        headers=admin_headers,
        json={"field": "productionStatus", "to": "not_applicable"},
    )
    assert na.status_code == 200
    assert na.json()["productionStatus"] == "not_applicable"
    completed = client.post(
        f"/api/v1/admin/orders/{express_no}/transition",
        headers=admin_headers,
        json={"field": "fulfillmentStatus", "to": "completed"},
    )
    assert completed.status_code == 200
    assert completed.json()["fulfillmentStatus"] == "completed"

    listing = client.get("/api/v1/admin/orders", headers=admin_headers, params={"limit": 10})
    assert listing.status_code == 200
    data = listing.json()
    assert data["total"] == 3
    assert len(data["items"]) == 3
    assert all(item["customerId"] for item in data["items"])
    assert all(isinstance(item["events"], list) for item in data["items"])

    filtered = client.get(
        "/api/v1/admin/orders",
        headers=admin_headers,
        params={"fulfillment": "express", "paymentStatus": "paid"},
    ).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["orderNo"] == express_no


class _ExplodingSession:
    """模拟数据库异常，并故意在异常文本里放入敏感串，验证不会泄漏给客户端。"""

    def __getattr__(self, name):
        def _boom(*args, **kwargs):
            raise OperationalError(
                "SELECT * FROM secret_table",
                {"token": "supersecretpass"},
                Exception(
                    "Access denied; dsn=mysql+pymysql://root:supersecretpass@127.0.0.1/secret"
                ),
            )

        return _boom


def test_error_structure_and_database_exception_does_not_leak(client):
    unknown = client.get("/api/v1/definitely-not-exist")
    assert unknown.status_code == 404
    assert unknown.json() == {
        "code": "NOT_FOUND",
        "message": "接口不存在",
        "field": None,
        "details": {},
    }

    invalid = client.post("/api/v1/checkout/quote", json={"fulfillment": "pickup"})
    assert invalid.status_code == 422
    body = invalid.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert body["field"] == "channel"
    assert isinstance(body["details"]["errors"], list)
    assert set(body) == {"code", "message", "field", "details"}

    def broken_db():
        yield _ExplodingSession()

    fastapi_app.dependency_overrides[get_db] = broken_db
    try:
        safe_client = TestClient(fastapi_app, raise_server_exceptions=False)
        health = safe_client.get("/api/v1/health")
        assert health.status_code == 503
        assert health.json()["status"] == "degraded"
        assert health.json()["database"] == {"connected": False}

        failed = safe_client.get("/api/v1/products", params={"channel": "local"})
        assert failed.status_code == 500
        assert failed.json() == {
            "code": "INTERNAL_ERROR",
            "message": "服务暂时不可用，请稍后再试",
            "field": None,
            "details": {},
        }
        text = failed.text.lower()
        for forbidden in ("supersecret", "mysql", "pymysql", "traceback", "sqlalchemy", "operationalerror"):
            assert forbidden not in text
    finally:
        fastapi_app.dependency_overrides.pop(get_db, None)

    healthy = client.get("/api/v1/health")
    assert healthy.status_code == 200
    assert healthy.json()["status"] == "ok"
    assert healthy.json()["database"] == {"connected": True}
