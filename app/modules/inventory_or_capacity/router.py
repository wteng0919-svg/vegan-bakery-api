from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.modules.inventory_or_capacity import service
from app.modules.inventory_or_capacity.schemas import AvailabilitySlotOut

router = APIRouter(tags=["availability"])


@router.get(
    "/availability/slots",
    response_model=list[AvailabilitySlotOut],
    response_model_exclude_none=True,
    summary="查询可预约时段与真实余量",
)
def get_availability_slots(
    fulfillment: str = Query(..., description="pickup / local_delivery / express"),
    sku_ids: list[str] = Query(default=[], alias="skuIds", description="可重复或逗号分隔"),
    from_: str | None = Query(default=None, alias="from", description="YYYY-MM-DD"),
    to: str | None = Query(default=None, description="YYYY-MM-DD（含）"),
    region_id: str | None = Query(default=None, alias="regionId"),
    db: Session = Depends(get_db),
) -> list[AvailabilitySlotOut]:
    normalized = service.normalize_sku_ids(sku_ids)
    date_from = service.parse_date_param(from_, "from") if from_ else None
    date_to = service.parse_date_param(to, "to") if to else None
    slots = service.get_slots(
        db,
        sku_ids=normalized,
        fulfillment=fulfillment,
        date_from=date_from,
        date_to=date_to,
        region_id=region_id,
    )
    return [service.serialize_slot(slot) for slot in slots]
