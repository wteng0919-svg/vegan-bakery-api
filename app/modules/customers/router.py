from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import CurrentCustomer, get_current_customer, get_db
from app.modules.customers import service
from app.modules.customers.schemas import CustomerOut, GuestAuthOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/guest", response_model=GuestAuthOut, summary="获取签名访客身份令牌")
def create_guest(db: Session = Depends(get_db)) -> GuestAuthOut:
    return service.create_guest_customer(db)


@router.get("/me", response_model=CustomerOut, summary="查看当前顾客身份")
def me(
    customer: CurrentCustomer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> CustomerOut:
    entity = service.get_customer_by_public_id(db, customer.public_id)
    return service.serialize_customer(entity)
