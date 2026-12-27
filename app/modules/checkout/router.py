from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.modules.checkout import options as options_service
from app.modules.checkout import service
from app.modules.checkout.schemas import CheckoutDraft, CheckoutOptionsOut, QuoteOut

router = APIRouter(prefix="/checkout", tags=["checkout"])


@router.get(
    "/options",
    response_model=CheckoutOptionsOut,
    summary="公共结算配置（门店/片区/快递/满减/取消说明，无需登录）",
)
def checkout_options(db: Session = Depends(get_db)) -> CheckoutOptionsOut:
    return options_service.build_checkout_options(db)


@router.post("/quote", response_model=QuoteOut, summary="结算试算（不占用容量）")
def quote(draft: CheckoutDraft, db: Session = Depends(get_db)) -> QuoteOut:
    return service.build_quote_result(db, draft).quote
