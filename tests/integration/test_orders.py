from __future__ import annotations

import re
from datetime import date

from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.modules.inventory_or_capacity.models import Inventory, SkuDailyCapacity, SlotCapacity
from app.modules.orders.models import (
    Order,
    OrderAddress,
    OrderEvent,
    OrderLine,
    OrderLineCustomization,
    ResourceReservation,
)
from tests.constants import (
    DELIVERY_SLOT,
    EXPRESS_SLOT,
    PICKUP_SLOT,
    PICKUP_SLOT_ALT,
)
from tests.helpers import (
    create_order,
    express_draft,
    local_delivery_draft,
    make_guest,
    pickup_draft,
)

ORDER_NO_RE = re.compile(r"^XNWB-\d{6}-[A-Z2-9]{10}$")


def _slot_counts(date_str: str, fulfillment: str, start: str) -> tuple[int, int]:
    with SessionLocal() as session:
        row = session.scalar(
            select(SlotCapacity).where(
                SlotCapacity.slot_date == date.fromisoformat(date_str),
                SlotCapacity.fulfillment == fulfillment,
                SlotCapacity.start_time == start,
            )
        )
        assert row is not None
        return row.reserved_quantity, row.confirmed_quantity


def _daily_counts(date_str: str, sku_id: str, fulfillment: str) -> tuple[int, int]:
    with SessionLocal() as session:
        row = session.scalar(
            select(SkuDailyCapacity).where(
                SkuDailyCapacity.capacity_date == date.fromisoformat(date_str),
                SkuDailyCapacity.sku_id == sku_id,
                SkuDailyCapacity.fulfillment == fulfillment,
            )
        )
        assert row is not None
        return row.reserved_quantity, row.confirmed_quantity


def _inventory(sku_id: str) -> tuple[int, int, int]:
    with SessionLocal() as session:
        row = session.get(Inventory, sku_id)
        assert row is not None
        return row.stock_quantity, row.reserved_quantity, row.sold_quantity


def _order_count() -> int:
    with SessionLocal() as session:
        return int(session.scalar(select(func.count(Order.id))) or 0)


def test_orders_require_customer_identity(client, guest):
    assert client.get("/api/v1/orders").status_code == 401
    missing = client.post("/api/v1/orders", json=pickup_draft())
    assert missing.status_code == 401
    assert missing.json()["code"] == "UNAUTHORIZED"

    bad = client.get("/api/v1/orders", headers={"Authorization": "Bearer not.a.valid.token"})
    assert bad.status_code == 401
    assert bad.json()["code"] == "UNAUTHORIZED"

    me = client.get("/api/v1/auth/me", headers=guest["headers"])
    assert me.status_code == 200
    assert me.json()["customerId"] == guest["customerId"]
    assert me.json()["kind"] == "guest"
    assert me.json()["createdAt"].endswith("Z")

    empty = client.get("/api/v1/orders", headers=guest["headers"])
    assert empty.status_code == 200
    assert empty.json() == []


def test_create_pickup_order_snapshot_reservations_and_ownership(client, guest):
    draft = pickup_draft(
        slot_id=PICKUP_SLOT,
        quantity=2,
        customizations={
            "plaque": "小满 生日快乐",
            "candles": "star",
            "card": "愿你新岁有光",
            "note": "",
        },
        client_request_id="order-flow-1",
    )
    response = create_order(client, guest, draft)
    assert response.status_code == 201, response.text
    order = response.json()

    assert ORDER_NO_RE.match(order["orderNo"])
    assert order["channel"] == "local"
    assert order["fulfillment"] == "pickup"
    assert order["paymentStatus"] == "unpaid"
    assert order["productionStatus"] == "pending"
    assert order["fulfillmentStatus"] == "unfulfilled"
    assert order["clientRequestId"] == "order-flow-1"
    assert order["createdAt"].endswith("Z")
    assert order["updatedAt"].endswith("Z")
    assert order["reservationExpiresAt"] == "2026-06-16T02:15:00.000Z"
    assert order["amounts"] == {
        "itemsSubtotalCents": 48200,
        "customizationTotalCents": 600,
        "shippingFeeCents": 0,
        "shippingLabel": "到店自取 · 免配送费",
        "discountCents": 2000,
        "discountLabel": "西安鲜作满 ¥268 减 ¥20",
        "totalCents": 46200,
    }
    assert order["contact"] == {"name": "林小满", "phone": "13800000000"}
    assert order["items"][0]["skuId"] == "berry-6in"
    assert order["items"][0]["productName"] == "莓好时光"
    assert order["items"][0]["unitPriceCents"] == 24100
    assert order["items"][0]["quantity"] == 2
    assert order["items"][0]["lineTotalCents"] == 48200
    assert len(order["items"][0]["customizations"]) == 3
    assert order["fulfillmentInfo"] == {
        "channel": "local",
        "fulfillment": "pickup",
        "label": "到店自取",
        "slotId": PICKUP_SLOT,
        "date": "2026-06-18",
        "dateLabel": "6月18日 周四",
        "timeLabel": "11:00–12:00",
        "storeName": "素屿·暖焙 西安演示店",
        "storeAddress": "西安市 · 演示街区 1 号（虚构地址，非真实门店）",
    }
    assert order["cancelPolicy"]

    # 数据库快照与预占
    with SessionLocal() as session:
        db_order = session.scalar(select(Order).where(Order.order_no == order["orderNo"]))
        assert db_order is not None
        assert db_order.payment_status == "unpaid"
        assert db_order.production_status == "pending"
        assert db_order.fulfillment_status == "unfulfilled"
        assert db_order.total_cents == 46200
        assert db_order.reservation_expires_at is not None
        address = session.get(OrderAddress, db_order.id)
        assert address.contact_name == "林小满"
        assert address.store_name == "素屿·暖焙 西安演示店"
        lines = session.scalars(select(OrderLine).where(OrderLine.order_id == db_order.id)).all()
        assert len(lines) == 1
        assert lines[0].product_name == "莓好时光"
        assert lines[0].base_price_cents == 23800
        assert lines[0].unit_price_cents == 24100
        customs = session.scalars(
            select(OrderLineCustomization).where(
                OrderLineCustomization.order_line_id == lines[0].id
            )
        ).all()
        assert len(customs) == 3
        assert any(c.option_key == "plaque" and c.value == "小满 生日快乐" for c in customs)
        reservations = session.scalars(
            select(ResourceReservation).where(ResourceReservation.order_id == db_order.id)
        ).all()
        assert len(reservations) == 2
        assert all(r.status == "held" for r in reservations)
        assert sum(r.quantity for r in reservations if r.slot_capacity_id) == 2
        assert sum(r.quantity for r in reservations if r.sku_daily_capacity_id) == 2
        assert session.scalar(
            select(func.count(OrderEvent.id)).where(
                OrderEvent.order_id == db_order.id, OrderEvent.event_type == "order_created"
            )
        ) == 1

    assert _slot_counts("2026-06-18", "pickup", "11:00") == (2, 0)
    assert _daily_counts("2026-06-18", "berry-6in", "pickup") == (2, 0)

    # 本人可读列表与详情
    listed = client.get("/api/v1/orders", headers=guest["headers"])
    assert listed.status_code == 200
    assert [o["orderNo"] for o in listed.json()] == [order["orderNo"]]
    detail = client.get(f"/api/v1/orders/{order['orderNo']}", headers=guest["headers"])
    assert detail.status_code == 200
    assert detail.json()["orderNo"] == order["orderNo"]

    # 其他顾客不能读取、取消或支付
    other = make_guest(client)
    assert client.get("/api/v1/orders", headers=other["headers"]).json() == []
    assert client.get(f"/api/v1/orders/{order['orderNo']}", headers=other["headers"]).status_code == 404
    assert (
        client.post(f"/api/v1/orders/{order['orderNo']}/cancel", headers=other["headers"]).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/orders/{order['orderNo']}/demo-pay", headers=other["headers"]
        ).status_code
        == 404
    )
    # 其他顾客下单后只看到自己的订单
    other_order = create_order(
        client,
        other,
        pickup_draft(slot_id=PICKUP_SLOT, client_request_id="other-owner-1"),
    )
    assert other_order.status_code == 201
    other_list = client.get("/api/v1/orders", headers=other["headers"]).json()
    assert [o["orderNo"] for o in other_list] == [other_order.json()["orderNo"]]
    assert [o["orderNo"] for o in client.get("/api/v1/orders", headers=guest["headers"]).json()] == [
        order["orderNo"]
    ]


def test_create_idempotency_scoped_per_customer(client, guest):
    draft = pickup_draft(slot_id=PICKUP_SLOT, quantity=1, client_request_id="idem-key-1")
    first = create_order(client, guest, draft)
    second = create_order(client, guest, draft)
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["orderNo"] == second.json()["orderNo"]
    assert _order_count() == 1
    assert _slot_counts("2026-06-18", "pickup", "11:00") == (1, 0)
    assert _daily_counts("2026-06-18", "berry-6in", "pickup") == (1, 0)

    # 同一幂等键下即使带篡改金额，也返回同一张订单
    tampered = {**draft, "totalCents": 1, "items": [{**draft["items"][0], "priceCents": 1}]}
    third = create_order(client, guest, tampered)
    assert third.status_code == 201
    assert third.json()["orderNo"] == first.json()["orderNo"]
    assert _order_count() == 1
    assert _slot_counts("2026-06-18", "pickup", "11:00") == (1, 0)

    # 不同顾客即使使用相同 clientRequestId 也是独立订单（不能误判为同一请求）
    other = make_guest(client)
    other_order = create_order(client, other, draft)
    assert other_order.status_code == 201
    assert other_order.json()["orderNo"] != first.json()["orderNo"]
    assert _order_count() == 2
    assert _slot_counts("2026-06-18", "pickup", "11:00") == (2, 0)

    # 不带 clientRequestId 的请求不会互相去重
    no_key_1 = create_order(
        client, guest, pickup_draft(slot_id=PICKUP_SLOT, client_request_id=None)
    )
    no_key_2 = create_order(
        client, guest, pickup_draft(slot_id=PICKUP_SLOT, client_request_id=None)
    )
    assert no_key_1.status_code == 201 and no_key_2.status_code == 201
    assert no_key_1.json()["orderNo"] != no_key_2.json()["orderNo"]
    assert _order_count() == 4
    assert _slot_counts("2026-06-18", "pickup", "11:00") == (4, 0)


def test_create_order_validation_errors_leave_no_trace(client, guest):
    base = pickup_draft(slot_id=PICKUP_SLOT, client_request_id="bad-1")

    def expect_error(draft, status, code, field):
        response = create_order(client, guest, draft)
        assert response.status_code == status, response.text
        body = response.json()
        assert body["code"] == code
        assert body["field"] == field
        assert set(body) == {"code", "message", "field", "details"}

    no_agreement = dict(base)
    no_agreement.pop("agreementAccepted")
    expect_error(no_agreement, 422, "VALIDATION_ERROR", "agreement")
    expect_error({**base, "agreementAccepted": False}, 422, "VALIDATION_ERROR", "agreement")

    expect_error({**base, "contact": {"name": "", "phone": "13800000000"}}, 422, "VALIDATION_ERROR", "contactName")
    expect_error({**base, "contact": {"name": "林小满", "phone": "12345"}}, 422, "VALIDATION_ERROR", "contactPhone")

    local_draft = local_delivery_draft(slot_id=DELIVERY_SLOT, detail="短地址", client_request_id="bad-local")
    response = create_order(client, guest, local_draft)
    assert response.status_code == 422
    assert response.json()["field"] == "localDetail"
    assert "至少 5 个字" in response.json()["message"]

    missing_region = local_delivery_draft(slot_id=DELIVERY_SLOT, client_request_id="bad-region")
    missing_region.pop("regionId")
    missing_region["address"] = {"detail": "演示路 18 号 2 单元 302 室"}
    expect_error(missing_region, 422, "REGION_REQUIRED", "regionId")

    good_address = {
        "province": "陕西省",
        "city": "西安市",
        "district": "雁塔区",
        "detail": "演示路 1 号 3 单元 502 室",
    }
    expect_error(
        express_draft(address={**good_address, "province": ""}, client_request_id="bad-prov"),
        422,
        "VALIDATION_ERROR",
        "province",
    )
    expect_error(
        express_draft(address={**good_address, "province": "火星省"}, client_request_id="bad-prov2"),
        422,
        "VALIDATION_ERROR",
        "province",
    )
    expect_error(
        express_draft(address={**good_address, "city": ""}, client_request_id="bad-city"),
        422,
        "VALIDATION_ERROR",
        "city",
    )
    expect_error(
        express_draft(address={**good_address, "district": ""}, client_request_id="bad-district"),
        422,
        "VALIDATION_ERROR",
        "district",
    )
    expect_error(
        express_draft(address={**good_address, "detail": "短"}, client_request_id="bad-detail"),
        422,
        "VALIDATION_ERROR",
        "expressDetail",
    )

    no_slot = dict(base)
    no_slot.pop("slotId")
    expect_error(no_slot, 422, "SLOT_REQUIRED", "slot")

    zero_qty = pickup_draft(slot_id=PICKUP_SLOT, quantity=0, client_request_id="bad-qty")
    expect_error(zero_qty, 422, "QUANTITY_LIMIT", "quantity:berry-6in")

    assert _order_count() == 0
    assert _slot_counts("2026-06-18", "pickup", "11:00") == (0, 0)


def test_create_express_order_ignores_tampered_status_and_amounts(client, guest):
    draft = express_draft(
        slot_id=EXPRESS_SLOT,
        quantity=3,
        customizations={"packaging": "gift"},
        client_request_id="express-flow-1",
    )
    draft.update(
        {
            "totalCents": 1,
            "paymentStatus": "paid",
            "productionStatus": "ready",
            "fulfillmentStatus": "shipped",
        }
    )
    draft["items"][0]["priceCents"] = 1
    response = create_order(client, guest, draft)
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["channel"] == "express"
    assert order["fulfillment"] == "express"
    assert order["paymentStatus"] == "unpaid"
    assert order["productionStatus"] == "pending"
    assert order["fulfillmentStatus"] == "unfulfilled"
    assert order["amounts"]["itemsSubtotalCents"] == 18300
    assert order["amounts"]["discountCents"] == 1000
    assert order["amounts"]["shippingFeeCents"] == 1200
    assert order["amounts"]["totalCents"] == 18500
    info = order["fulfillmentInfo"]
    assert info["label"] == "全国快递"
    assert info["slotId"] == EXPRESS_SLOT
    assert info["date"] == "2026-06-18"
    assert info["dateLabel"] == "6月18日 周四"
    assert info["timeLabel"] == "预计发货日（非到达日）"
    assert info["addressText"] == "陕西省 西安市 雁塔区 演示路 1 号 3 单元 502 室"
    assert "预计发货日" in info["shipNote"]

    assert _slot_counts("2026-06-18", "express", "") == (3, 0)
    assert _daily_counts("2026-06-18", "loaf-whole", "express") == (3, 0)
    assert _inventory("loaf-whole") == (50, 3, 0)


def test_create_local_delivery_order_snapshot_and_region_capacity(client, guest):
    draft = local_delivery_draft(
        slot_id=DELIVERY_SLOT,
        sku_id="forest-6in",
        region_id="south",
        quantity=1,
        detail="演示路 18 号 2 单元 302 室",
        client_request_id="delivery-flow-1",
    )
    response = create_order(client, guest, draft)
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["fulfillmentInfo"]["regionId"] == "south"
    assert order["fulfillmentInfo"]["regionName"] == "演示片区 · 城南"
    assert (
        order["fulfillmentInfo"]["addressText"]
        == "演示市 · 演示片区 · 城南 · 演示路 18 号 2 单元 302 室"
    )
    assert order["amounts"]["shippingFeeCents"] == 1000
    assert order["amounts"]["totalCents"] == 26800

    from tests.helpers import get_slots

    south = get_slots(
        client,
        fulfillment="local_delivery",
        sku_ids="forest-6in",
        date_from="2026-06-18",
        date_to="2026-06-18",
        region_id="south",
    )
    slot = next(s for s in south if s["id"] == DELIVERY_SLOT)
    assert slot["capacity"] == 3
    assert slot["remaining"] == 2
    near = next(
        s
        for s in get_slots(
            client,
            fulfillment="local_delivery",
            sku_ids="forest-6in",
            date_from="2026-06-18",
            date_to="2026-06-18",
            region_id="near",
        )
        if s["id"] == DELIVERY_SLOT
    )
    assert near["remaining"] == 3  # 共享容量 4 - 已预占 1


def test_cancel_releases_capacity_and_is_effectively_idempotent(client, admin_headers, guest):
    setup = client.put(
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
    assert setup.status_code == 200

    other = make_guest(client)
    draft_a = pickup_draft(slot_id=PICKUP_SLOT_ALT, quantity=1, client_request_id="cancel-a")
    order_a = create_order(client, guest, draft_a)
    assert order_a.status_code == 201, order_a.text
    order_no = order_a.json()["orderNo"]
    assert _slot_counts("2026-06-18", "pickup", "14:00") == (1, 0)

    blocked = create_order(
        client,
        other,
        pickup_draft(slot_id=PICKUP_SLOT_ALT, quantity=1, client_request_id="cancel-b"),
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "SLOT_UNAVAILABLE"
    assert blocked.json()["field"] == "slot"

    # 非所有者取消返回 404
    assert (
        client.post(f"/api/v1/orders/{order_no}/cancel", headers=other["headers"]).status_code == 404
    )

    cancelled = client.post(f"/api/v1/orders/{order_no}/cancel", headers=guest["headers"])
    assert cancelled.status_code == 200, cancelled.text
    body = cancelled.json()
    assert body["paymentStatus"] == "unpaid"
    assert body["productionStatus"] == "cancelled"
    assert body["fulfillmentStatus"] == "cancelled"
    assert body["cancelReason"] == "customer"
    assert body["cancelledAt"].endswith("Z")
    assert _slot_counts("2026-06-18", "pickup", "14:00") == (0, 0)
    assert _daily_counts("2026-06-18", "berry-6in", "pickup") == (0, 0)
    with SessionLocal() as session:
        reservations = session.scalars(
            select(ResourceReservation)
            .join(Order, Order.id == ResourceReservation.order_id)
            .where(Order.order_no == order_no)
        ).all()
        assert len(reservations) == 2
        assert all(r.status == "released" and r.released_at is not None for r in reservations)
        events = session.scalars(
            select(OrderEvent)
            .join(Order, Order.id == OrderEvent.order_id)
            .where(Order.order_no == order_no, OrderEvent.event_type == "order_cancelled")
        ).all()
        assert len(events) == 1

    # 重复取消：返回 ORDER_CANCELLED，且不会重复释放
    again = client.post(f"/api/v1/orders/{order_no}/cancel", headers=guest["headers"])
    assert again.status_code == 409
    assert again.json()["code"] == "ORDER_CANCELLED"
    assert _slot_counts("2026-06-18", "pickup", "14:00") == (0, 0)
    assert _daily_counts("2026-06-18", "berry-6in", "pickup") == (0, 0)
    with SessionLocal() as session:
        events = session.scalars(
            select(OrderEvent)
            .join(Order, Order.id == OrderEvent.order_id)
            .where(Order.order_no == order_no, OrderEvent.event_type == "order_cancelled")
        ).all()
        assert len(events) == 1

    # 容量释放后其他顾客可以成功占用
    retry = create_order(
        client,
        other,
        pickup_draft(slot_id=PICKUP_SLOT_ALT, quantity=1, client_request_id="cancel-b"),
    )
    assert retry.status_code == 201, retry.text
    retry_order_no = retry.json()["orderNo"]
    assert _slot_counts("2026-06-18", "pickup", "14:00") == (1, 0)

    # 已支付订单不可在线取消
    paid = client.post(f"/api/v1/orders/{retry_order_no}/demo-pay", headers=other["headers"])
    assert paid.status_code == 200, paid.text
    assert paid.json()["paymentStatus"] == "paid"
    cannot = client.post(f"/api/v1/orders/{retry_order_no}/cancel", headers=other["headers"])
    assert cannot.status_code == 409
    assert cannot.json()["code"] == "CANNOT_CANCEL"
    assert cannot.json()["field"] == "order"
