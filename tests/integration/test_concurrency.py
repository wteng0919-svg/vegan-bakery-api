from __future__ import annotations

import threading
from datetime import date

from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.core.errors import AppError
from app.modules.customers.models import Customer
from app.modules.inventory_or_capacity.models import SkuDailyCapacity, SlotCapacity
from app.modules.orders.models import Order, ResourceReservation
from app.modules.orders.service import create_order
from app.modules.payments.models import Payment, PaymentEvent
from app.modules.payments.service import handle_payment_success
from app.modules.checkout.schemas import CheckoutDraft
from tests.constants import FIXED_NOW, PICKUP_SLOT, PICKUP_SLOT_ALT
from tests.helpers import create_order as api_create_order
from tests.helpers import make_guest, pickup_draft


def _customer_db_id(public_id: str) -> int:
    with SessionLocal() as session:
        customer = session.scalar(select(Customer).where(Customer.public_id == public_id))
        assert customer is not None
        return customer.id


def _run_concurrently(functions):
    barrier = threading.Barrier(len(functions))
    results: list[tuple] = []
    lock = threading.Lock()

    def runner(index: int, fn):
        try:
            barrier.wait(timeout=10)
            value = fn()
            with lock:
                results.append((index, "ok", value))
        except AppError as exc:
            with lock:
                results.append((index, "app_error", exc.code, exc.field))
        except Exception as exc:  # noqa: BLE001 - 测试中记录任何异常类型
            with lock:
                results.append((index, "exception", type(exc).__name__, str(exc)[:300]))

    threads = [threading.Thread(target=runner, args=(index, fn)) for index, fn in enumerate(functions)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(not thread.is_alive() for thread in threads)
    return results


def _set_slot_capacity_one(client, admin_headers):
    response = client.put(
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
    assert response.status_code == 200, response.text


def _slot_occ(start: str = "14:00") -> tuple[int, int]:
    with SessionLocal() as session:
        row = session.scalar(
            select(SlotCapacity).where(
                SlotCapacity.slot_date == date(2026, 6, 18),
                SlotCapacity.fulfillment == "pickup",
                SlotCapacity.start_time == start,
            )
        )
        assert row is not None
        return row.reserved_quantity, row.confirmed_quantity


def test_two_customers_compete_for_last_slot_only_one_wins(client, admin_headers):
    _set_slot_capacity_one(client, admin_headers)
    guest_a = make_guest(client)
    guest_b = make_guest(client)
    entries = [
        (guest_a, _customer_db_id(guest_a["customerId"]), "race-customer-a"),
        (guest_b, _customer_db_id(guest_b["customerId"]), "race-customer-b"),
    ]

    def make_fn(guest, customer_id: int, request_id: str):
        draft = CheckoutDraft.model_validate(
            pickup_draft(
                slot_id=PICKUP_SLOT_ALT,
                quantity=1,
                client_request_id=request_id,
            )
        )

        def run():
            with SessionLocal() as session:
                order = create_order(
                    session,
                    draft,
                    customer_id=customer_id,
                    customer_public_id=guest["customerId"],
                    now=FIXED_NOW,
                )
                return order.order_no

        return run

    results = _run_concurrently(
        [make_fn(guest, cid, request_id) for guest, cid, request_id in entries]
    )
    ok = [r for r in results if r[1] == "ok"]
    errors = [r for r in results if r[1] == "app_error"]
    exceptions = [r for r in results if r[1] == "exception"]
    assert exceptions == [], results
    assert len(ok) == 1, results
    assert len(errors) == 1, results
    assert errors[0][2] == "SLOT_UNAVAILABLE"
    assert errors[0][3] == "slot"

    with SessionLocal() as session:
        assert session.scalar(select(func.count(Order.id))) == 1
        order = session.scalar(select(Order))
        assert order.payment_status == "unpaid"
    assert _slot_occ("14:00") == (1, 0)
    with SessionLocal() as session:
        daily = session.scalar(
            select(SkuDailyCapacity).where(
                SkuDailyCapacity.capacity_date == date(2026, 6, 18),
                SkuDailyCapacity.sku_id == "berry-6in",
                SkuDailyCapacity.fulfillment == "pickup",
            )
        )
        assert daily is not None and daily.reserved_quantity == 1
        assert session.scalar(select(func.count(ResourceReservation.id))) == 2


def test_concurrent_same_client_request_id_creates_single_order(client, guest):
    customer_id = _customer_db_id(guest["customerId"])
    draft = CheckoutDraft.model_validate(
        pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=1,
            client_request_id="race-same-key",
        )
    )

    def run():
        with SessionLocal() as session:
            order = create_order(
                session,
                draft,
                customer_id=customer_id,
                customer_public_id=guest["customerId"],
                now=FIXED_NOW,
            )
            return order.order_no

    results = _run_concurrently([run, run])
    assert all(r[1] == "ok" for r in results), results
    order_nos = {r[2] for r in results}
    assert len(order_nos) == 1
    with SessionLocal() as session:
        assert session.scalar(select(func.count(Order.id))) == 1
        assert session.scalar(select(func.count(ResourceReservation.id))) == 2
    assert _slot_occ("11:00") == (1, 0)


def test_concurrent_duplicate_payment_notifications_only_apply_once(client, guest):
    created = api_create_order(
        client,
        guest,
        pickup_draft(slot_id=PICKUP_SLOT, quantity=1, client_request_id="race-pay-order"),
    )
    assert created.status_code == 201, created.text
    order_no = created.json()["orderNo"]
    total = created.json()["amounts"]["totalCents"]

    def notify():
        with SessionLocal() as session:
            outcome = handle_payment_success(
                session,
                provider="mock",
                event_id="evt-race-1",
                order_no=order_no,
                amount_cents=total,
                provider_transaction_id="TXN-RACE-1",
                now=FIXED_NOW,
            )
            return outcome.outcome

    results = _run_concurrently([notify, notify])
    assert all(r[1] == "ok" for r in results), results
    assert sorted(r[2] for r in results) == ["duplicate_event", "paid"]

    with SessionLocal() as session:
        assert session.scalar(select(func.count(Payment.id))) == 1
        assert session.scalar(select(func.count(PaymentEvent.id))) == 1
        order = session.scalar(select(Order).where(Order.order_no == order_no))
        assert order is not None and order.payment_status == "paid"
    assert _slot_occ("11:00") == (0, 1)
