from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.modules.checkout import service
from app.modules.checkout.schemas import CheckoutDraft, QuoteOut

router = APIRouter(prefix="/checkout", tags=["checkout"])


@router.post("/quote", response_model=QuoteOut, summary="结算试算（不占用容量）")
def quote(draft: CheckoutDraft, db: Session = Depends(get_db)) -> QuoteOut:
    return service.build_quote_result(db, draft).quote
