from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.errors import not_found
from app.core.security import create_token
from app.modules.customers.models import Customer
from app.modules.customers.schemas import CustomerOut, GuestAuthOut


def issue_customer_token(customer: Customer, *, now: datetime | None = None) -> tuple[str, datetime]:
    settings = get_settings()
    return create_token(
        customer.public_id,
        "customer",
        expires_delta=timedelta(days=settings.customer_token_ttl_days),
        extra={"kind": customer.kind},
        now=now,
    )


def create_guest_customer(session: Session, *, now: datetime | None = None) -> GuestAuthOut:
    current = now or clock.utcnow()
    customer = Customer(kind="guest", public_id=str(uuid.uuid4()))
    with session.begin():
        session.add(customer)
        session.flush()
    token, expires_at = issue_customer_token(customer, now=current)
    return GuestAuthOut(
        customer_id=customer.public_id,
        token=token,
        token_type="Bearer",
        expires_at=clock.iso_utc(expires_at) or "",
    )


def get_customer_by_public_id(session: Session, public_id: str) -> Customer:
    customer = session.scalar(select(Customer).where(Customer.public_id == public_id))
    if customer is None:
        raise not_found("顾客身份不存在", field="customer")
    return customer


def serialize_customer(customer: Customer) -> CustomerOut:
    return CustomerOut(
        customer_id=customer.public_id,
        kind=customer.kind,
        nickname=customer.nickname,
        phone=customer.phone,
        created_at=clock.iso_utc(customer.created_at) or "",
    )
