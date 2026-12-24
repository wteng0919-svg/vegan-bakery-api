from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.core import clock
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.errors import AppError
from app.modules.inventory_or_capacity.models import Inventory, SkuDailyCapacity, SlotCapacity
from app.modules.orders.lifecycle import expire_overdue_orders
from app.modules.orders.models import Order, OrderEvent, ResourceReservation
from app.modules.payments.models import Payment, PaymentEvent, Refund
from app.modules.payments.service import complete_mock_refund, handle_payment_success
from tests.constants import EXPRESS_SLOT, FIXED_NOW, PICKUP_SLOT, PICKUP_SLOT_ALT
from tests.helpers import create_order, express_draft, get_slots, make_guest, pickup_draft


def _slot(date_str: str, fulfillment: str, start: str) -> tuple[int, int]:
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


def _daily(date_str: str, sku_id: str, fulfillment: str) -> tuple[int, int]:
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


def _count(model, **filters) -> int:
    with SessionLocal() as session:
        query = select(func.count()).select_from(model)
        for key, value in filters.items():
            query = query.where(getattr(model, key) == value)
        return int(session.scalar(query) or 0)


def _db_order(order_no: str) -> Order:
    with SessionLocal() as session:
        order = session.scalar(select(Order).where(Order.order_no == order_no))
        assert order is not None
        return order


def test_demo_pay_success_and_repeat_is_idempotent(client, guest):
    created = create_order(
        client,
        guest,
        pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=2,
            customizations={"candles": "star"},
            client_request_id="pay-ok-1",
        ),
    )
    assert created.status_code == 201, created.text
    order_no = created.json()["orderNo"]
    assert _slot("2026-06-18", "pickup", "11:00") == (2, 0)

    paid = client.post(f"/api/v1/orders/{order_no}/demo-pay", headers=guest["headers"])
    assert paid.status_code == 200, paid.text
    body = paid.json()
    assert body["paymentStatus"] == "paid"
    assert body["paidAt"].endswith("Z")
    # 支付与制作、履约是三个独立字段：支付成功不会推进制作/履约状态
    assert body["productionStatus"] == "pending"
    assert body["fulfillmentStatus"] == "unfulfilled"
    assert _slot("2026-06-18", "pickup", "11:00") == (0, 2)
    assert _daily("2026-06-18", "berry-6in", "pickup") == (0, 2)
    assert _count(Payment) == 1
    with SessionLocal() as session:
        payment = session.scalar(select(Payment))
        assert payment.status == "succeeded"
        assert payment.provider == "mock"
        assert payment.amount_cents == 46200
        assert payment.provider_transaction_id
        assert session.scalar(select(func.count(PaymentEvent.id))) == 1

    again = client.post(f"/api/v1/orders/{order_no}/demo-pay", headers=guest["headers"])
    assert again.status_code == 200
    assert again.json()["orderNo"] == order_no
    assert again.json()["paidAt"] == body["paidAt"]
    assert _count(Payment) == 1
    assert _slot("2026-06-18", "pickup", "11:00") == (0, 2)
    assert _daily("2026-06-18", "berry-6in", "pickup") == (0, 2)
    assert _count(OrderEvent, event_type="payment_succeeded") == 1


def test_demo_pay_rejects_cancelled_and_disabled_environments(client, guest, monkeypatch):
    created = create_order(
        client, guest, pickup_draft(slot_id=PICKUP_SLOT, client_request_id="pay-cancel-1")
    )
    order_no = created.json()["orderNo"]
    assert client.post(f"/api/v1/orders/{order_no}/cancel", headers=guest["headers"]).status_code == 200
    cancelled_pay = client.post(f"/api/v1/orders/{order_no}/demo-pay", headers=guest["headers"])
    assert cancelled_pay.status_code == 409
    assert cancelled_pay.json()["code"] == "ORDER_CANCELLED"
    assert _count(Payment) == 0

    # 生产配置下模拟支付必须不可用（即使 PAYMENT_MODE 被误配为 mock）
    second = create_order(
        client,
        guest,
        pickup_draft(slot_id=PICKUP_SLOT_ALT, client_request_id="pay-prod-1"),
    )
    assert second.status_code == 201, second.text
    second_no = second.json()["orderNo"]
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "production")
    blocked = client.post(f"/api/v1/orders/{second_no}/demo-pay", headers=guest["headers"])
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "FORBIDDEN"
    assert blocked.json()["field"] == "payment"
    assert _db_order(second_no).payment_status == "unpaid"
    assert _count(Payment) == 0

    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr(settings, "payment_mode", "disabled")
    blocked_mode = client.post(f"/api/v1/orders/{second_no}/demo-pay", headers=guest["headers"])
    assert blocked_mode.status_code == 403
    assert _db_order(second_no).payment_status == "unpaid"
    assert _count(Payment) == 0


def test_availability_ignores_expired_holds_and_worker_is_idempotent(client, guest, monkeypatch):
    created = create_order(
        client,
        guest,
        pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=2,
            customizations={"candles": "star"},
            client_request_id="expire-1",
        ),
    )
    assert created.status_code == 201, created.text
    order_no = created.json()["orderNo"]

    def remaining_now() -> int:
        slots = get_slots(
            client,
            fulfillment="pickup",
            sku_ids="berry-6in",
            date_from="2026-06-18",
            date_to="2026-06-18",
        )
        return next(s for s in slots if s["id"] == PICKUP_SLOT)["remaining"]

    assert remaining_now() == 4  # 6 - 2
    assert _slot("2026-06-18", "pickup", "11:00") == (2, 0)

    later = FIXED_NOW + timedelta(minutes=16)
    monkeypatch.setattr(clock, "utcnow", lambda: later)

    # 读取时即可识别已过期的占用：worker 未跑，但余量已恢复
    assert _slot("2026-06-18", "pickup", "11:00") == (2, 0)  # 计数尚未清理
    assert remaining_now() == 6

    with SessionLocal() as session:
        assert expire_overdue_orders(session, now=later, limit=10) == 1
    expired = _db_order(order_no)
    assert expired.fulfillment_status == "cancelled"
    assert expired.production_status == "cancelled"
    assert expired.payment_status == "unpaid"
    assert expired.cancel_reason == "expired"
    assert expired.cancelled_at is not None
    assert _slot("2026-06-18", "pickup", "11:00") == (0, 0)
    assert _daily("2026-06-18", "berry-6in", "pickup") == (0, 0)
    assert _count(OrderEvent, event_type="order_expired") == 1
    assert remaining_now() == 6

    # 重复执行幂等
    with SessionLocal() as session:
        assert expire_overdue_orders(session, now=later, limit=10) == 0
    assert _count(OrderEvent, event_type="order_expired") == 1
    assert _slot("2026-06-18", "pickup", "11:00") == (0, 0)

    # 已过期取消的订单不能支付也不能再次取消
    pay = client.post(f"/api/v1/orders/{order_no}/demo-pay", headers=guest["headers"])
    assert pay.status_code == 409
    assert pay.json()["code"] == "ORDER_CANCELLED"
    cancel = client.post(f"/api/v1/orders/{order_no}/cancel", headers=guest["headers"])
    assert cancel.status_code == 409
    assert cancel.json()["code"] == "ORDER_CANCELLED"
    assert _count(Payment) == 0


def test_demo_pay_after_expiry_commits_expiry_and_releases(client, guest, monkeypatch):
    created = create_order(
        client, guest, pickup_draft(slot_id=PICKUP_SLOT, client_request_id="expire-pay-1")
    )
    order_no = created.json()["orderNo"]
    later = FIXED_NOW + timedelta(minutes=16)
    monkeypatch.setattr(clock, "utcnow", lambda: later)

    response = client.post(f"/api/v1/orders/{order_no}/demo-pay", headers=guest["headers"])
    assert response.status_code == 409
    assert response.json()["code"] == "ORDER_CANCELLED"
    assert "超时" in response.json()["message"]
    order = _db_order(order_no)
    assert order.fulfillment_status == "cancelled"
    assert order.cancel_reason == "expired"
    assert order.payment_status == "unpaid"
    assert _slot("2026-06-18", "pickup", "11:00") == (0, 0)
    assert _daily("2026-06-18", "berry-6in", "pickup") == (0, 0)
    assert _count(Payment) == 0
    with SessionLocal() as session:
        assert expire_overdue_orders(session, now=later) == 0


def test_new_order_lazily_releases_expired_hold_without_worker(
    client, admin_headers, monkeypatch
):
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
    guest_a = make_guest(client)
    guest_b = make_guest(client)
    first = create_order(
        client, guest_a, pickup_draft(slot_id=PICKUP_SLOT_ALT, client_request_id="lazy-a2")
    )
    assert first.status_code == 201, first.text
    first_no = first.json()["orderNo"]

    later = FIXED_NOW + timedelta(minutes=16)
    monkeypatch.setattr(clock, "utcnow", lambda: later)
    second = create_order(
        client, guest_b, pickup_draft(slot_id=PICKUP_SLOT_ALT, client_request_id="lazy-b2")
    )
    assert second.status_code == 201, second.text
    second_no = second.json()["orderNo"]

    assert _db_order(first_no).fulfillment_status == "cancelled"
    assert _db_order(first_no).cancel_reason == "expired"
    assert _db_order(second_no).payment_status == "unpaid"
    assert _db_order(second_no).fulfillment_status == "unfulfilled"
    assert _slot("2026-06-18", "pickup", "14:00") == (1, 0)
    assert _daily("2026-06-18", "berry-6in", "pickup") == (1, 0)
    with SessionLocal() as session:
        reservations_a = session.scalars(
            select(ResourceReservation)
            .join(Order, Order.id == ResourceReservation.order_id)
            .where(Order.order_no == first_no)
        ).all()
        reservations_b = session.scalars(
            select(ResourceReservation)
            .join(Order, Order.id == ResourceReservation.order_id)
            .where(Order.order_no == second_no)
        ).all()
        assert all(r.status == "released" for r in reservations_a)
        assert all(r.status == "held" for r in reservations_b)
        assert expire_overdue_orders(session, now=later) == 0


def test_late_payment_after_expiry_creates_single_refund_without_restoring_capacity(
    client, guest, monkeypatch
):
    created = create_order(
        client,
        guest,
        pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=2,
            customizations={"candles": "star"},
            client_request_id="late-pay-1",
        ),
    )
    assert created.status_code == 201, created.text
    order_no = created.json()["orderNo"]
    total = created.json()["amounts"]["totalCents"]
    assert total == 46200

    later = FIXED_NOW + timedelta(minutes=16)
    with SessionLocal() as session:
        assert expire_overdue_orders(session, now=later) == 1
    assert _slot("2026-06-18", "pickup", "11:00") == (0, 0)

    with SessionLocal() as session:
        outcome = handle_payment_success(
            session,
            provider="mock",
            event_id="evt-late-1",
            order_no=order_no,
            amount_cents=total,
            provider_transaction_id="TXN-LATE-1",
            payload={"simulated": True},
            now=later,
        )
    assert outcome.outcome == "refund_pending"
    assert outcome.refund_id is not None
    order = _db_order(order_no)
    assert order.fulfillment_status == "cancelled"
    assert order.production_status == "cancelled"
    assert order.paid_at is None
    assert order.payment_status == "refunding"
    # 支付晚到绝不恢复或确认容量
    assert _slot("2026-06-18", "pickup", "11:00") == (0, 0)
    assert _daily("2026-06-18", "berry-6in", "pickup") == (0, 0)
    assert _count(Payment) == 1
    assert _count(Refund) == 1
    assert _count(OrderEvent, event_type="payment_after_close") == 1
    with SessionLocal() as session:
        payment = session.scalar(select(Payment))
        refund = session.scalar(select(Refund))
        assert payment.status == "refund_pending"
        assert payment.provider_transaction_id == "TXN-LATE-1"
        assert refund.status == "pending"
        assert refund.amount_cents == total
        assert refund.payment_id == payment.id

    # 同一通知重复到达：幂等
    with SessionLocal() as session:
        dup_event = handle_payment_success(
            session,
            provider="mock",
            event_id="evt-late-1",
            order_no=order_no,
            amount_cents=total,
            provider_transaction_id="TXN-LATE-1",
            now=later + timedelta(seconds=5),
        )
    assert dup_event.outcome == "duplicate_event"
    assert _count(Payment) == 1
    assert _count(Refund) == 1

    # 同一渠道交易号、不同事件号：仍不重复收款/退款
    with SessionLocal() as session:
        dup_txn = handle_payment_success(
            session,
            provider="mock",
            event_id="evt-late-2",
            order_no=order_no,
            amount_cents=total,
            provider_transaction_id="TXN-LATE-1",
            now=later + timedelta(seconds=10),
        )
    assert dup_txn.outcome == "duplicate_payment"
    assert _count(Payment) == 1
    assert _count(Refund) == 1

    # 模拟退款：重复调用幂等，不产生第二笔退款
    with SessionLocal() as session:
        assert complete_mock_refund(session, order_no=order_no, now=later + timedelta(minutes=1)) == "refunded"
    order = _db_order(order_no)
    assert order.payment_status == "refunded"
    assert _count(Refund) == 1
    with SessionLocal() as session:
        assert complete_mock_refund(session, order_no=order_no, now=later + timedelta(minutes=2)) == "already_refunded"
        payment = session.scalar(select(Payment))
        refund = session.scalar(select(Refund))
        assert payment.status == "refunded"
        assert refund.status == "succeeded"
    assert _count(Refund) == 1
    assert _count(OrderEvent, event_type="refund_completed") == 1


def test_late_payment_when_expired_but_worker_not_run(client, guest):
    created = create_order(
        client, guest, express_draft(slot_id=EXPRESS_SLOT, client_request_id="late-express-1")
    )
    assert created.status_code == 201, created.text
    order_no = created.json()["orderNo"]
    total = created.json()["amounts"]["totalCents"]
    assert _inventory("loaf-whole") == (50, 1, 0)

    later = FIXED_NOW + timedelta(minutes=16)
    with SessionLocal() as session:
        outcome = handle_payment_success(
            session,
            provider="mock",
            event_id="evt-late-express-1",
            order_no=order_no,
            amount_cents=total,
            provider_transaction_id="TXN-LATE-EXPRESS-1",
            now=later,
        )
    assert outcome.outcome == "refund_pending"
    order = _db_order(order_no)
    assert order.fulfillment_status == "cancelled"
    assert order.cancel_reason == "expired"
    assert order.payment_status == "refunding"
    # 过期后到账不扣库存、不占容量
    assert _inventory("loaf-whole") == (50, 0, 0)
    assert _slot("2026-06-18", "express", "") == (0, 0)
    assert _daily("2026-06-18", "loaf-whole", "express") == (0, 0)
    assert _count(Refund) == 1


def test_payment_callback_duplicate_events_idempotent(client, guest):
    created = create_order(
        client,
        guest,
        pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=2,
            customizations={"candles": "star"},
            client_request_id="callback-ok-1",
        ),
    )
    order_no = created.json()["orderNo"]
    total = created.json()["amounts"]["totalCents"]
    assert _slot("2026-06-18", "pickup", "11:00") == (2, 0)

    with SessionLocal() as session:
        outcome = handle_payment_success(
            session,
            provider="mock",
            event_id="evt-ok-1",
            order_no=order_no,
            amount_cents=total,
            provider_transaction_id="TXN-OK-1",
        )
    assert outcome.outcome == "paid"
    assert _db_order(order_no).payment_status == "paid"
    assert _slot("2026-06-18", "pickup", "11:00") == (0, 2)
    assert _daily("2026-06-18", "berry-6in", "pickup") == (0, 2)
    assert _count(Payment) == 1

    with SessionLocal() as session:
        assert (
            handle_payment_success(
                session,
                provider="mock",
                event_id="evt-ok-1",
                order_no=order_no,
                amount_cents=total,
                provider_transaction_id="TXN-OK-1",
            ).outcome
            == "duplicate_event"
        )
    with SessionLocal() as session:
        assert (
            handle_payment_success(
                session,
                provider="mock",
                event_id="evt-ok-2",
                order_no=order_no,
                amount_cents=total,
                provider_transaction_id="TXN-OK-1",
            ).outcome
            == "duplicate_payment"
        )
    with SessionLocal() as session:
        assert (
            handle_payment_success(
                session,
                provider="mock",
                event_id="evt-ok-3",
                order_no=order_no,
                amount_cents=total,
                provider_transaction_id="TXN-OK-2",
            ).outcome
            == "already_paid"
        )
    assert _slot("2026-06-18", "pickup", "11:00") == (0, 2)
    assert _daily("2026-06-18", "berry-6in", "pickup") == (0, 2)
    assert _count(Payment) == 1
    assert _count(OrderEvent, event_type="payment_succeeded") == 1


def test_payment_amount_mismatch_is_rejected(client, guest):
    created = create_order(
        client, guest, pickup_draft(slot_id=PICKUP_SLOT, client_request_id="amount-mismatch-1")
    )
    order_no = created.json()["orderNo"]
    with SessionLocal() as session:
        with pytest.raises(AppError) as exc:
            handle_payment_success(
                session,
                provider="mock",
                event_id="evt-bad-amount",
                order_no=order_no,
                amount_cents=1,
                provider_transaction_id="TXN-BAD-AMOUNT",
            )
    assert exc.value.code == "VALIDATION_ERROR"
    assert exc.value.field == "amountCents"
    assert _db_order(order_no).payment_status == "unpaid"
    assert _count(Payment) == 0
    assert _slot("2026-06-18", "pickup", "11:00") == (1, 0)
