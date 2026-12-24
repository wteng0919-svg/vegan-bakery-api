from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import CurrentAdmin, get_current_admin, get_db
from app.modules.admin import service
from app.modules.admin.schemas import (
    AdminLoginIn,
    AdminProfileOut,
    AdminTokenOut,
    ProductUpdateIn,
    RefundProcessOut,
    SkuUpdateIn,
    UpdatedCountOut,
)
from app.modules.catalog.schemas import ProductOut
from app.modules.inventory_or_capacity import service as capacity_service
from app.modules.inventory_or_capacity.schemas import (
    InventoryOut,
    InventoryUpsertIn,
    SkuDailyCapacityOut,
    SkuDailyCapacityUpsertIn,
    SlotCapacityOut,
    SlotCapacityUpsertIn,
)
from app.modules.orders.schemas import AdminOrderListOut, AdminOrderOut, OrderTransitionIn

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/auth/login", response_model=AdminTokenOut, summary="管理员登录（独立认证）")
def admin_login(payload: AdminLoginIn, db: Session = Depends(get_db)) -> AdminTokenOut:
    return service.login_admin(db, payload)


@router.get("/me", response_model=AdminProfileOut, summary="当前管理员")
def admin_me(admin: CurrentAdmin = Depends(get_current_admin)) -> AdminProfileOut:
    return AdminProfileOut(
        id=admin.id, username=admin.username, display_name=admin.display_name, role=admin.role
    )


# ----------------------------- 商品 -----------------------------


@router.get(
    "/products",
    response_model=list[ProductOut],
    response_model_exclude_none=True,
    summary="后台商品列表（含下架）",
)
def admin_products(
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[ProductOut]:
    return service.admin_list_products(db)


@router.patch(
    "/products/{product_id}",
    response_model=ProductOut,
    response_model_exclude_none=True,
    summary="修改商品信息/上下架/销售通道",
)
def admin_update_product(
    product_id: str,
    payload: ProductUpdateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> ProductOut:
    return service.update_product(db, product_id, payload)


@router.patch(
    "/skus/{sku_id}",
    response_model=ProductOut,
    response_model_exclude_none=True,
    summary="修改 SKU 价格/限购/履约方式/上下架",
)
def admin_update_sku(
    sku_id: str,
    payload: SkuUpdateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> ProductOut:
    return service.update_sku(db, sku_id, payload)


# ----------------------------- 容量 / 库存 -----------------------------


@router.put("/capacities/slots", response_model=UpdatedCountOut, summary="批量设置时段容量")
def admin_upsert_slot_capacities(
    payload: SlotCapacityUpsertIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> UpdatedCountOut:
    with db.begin():
        updated = capacity_service.upsert_slot_capacities(
            db,
            date_from=payload.date_from,
            date_to=payload.date_to,
            fulfillment=payload.fulfillment,
            start_time=payload.start_time,
            end_time=payload.end_time,
            capacity=payload.capacity,
            is_closed=payload.is_closed,
            reason=payload.reason,
        )
    return UpdatedCountOut(updated=updated)


@router.get(
    "/capacities/slots", response_model=list[SlotCapacityOut], summary="查看时段容量"
)
def admin_list_slot_capacities(
    date_from: str = Query(..., alias="dateFrom"),
    date_to: str = Query(..., alias="dateTo"),
    fulfillment: str | None = Query(default=None),
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[SlotCapacityOut]:
    return capacity_service.list_slot_capacities(
        db, date_from=date_from, date_to=date_to, fulfillment=fulfillment
    )


@router.put(
    "/capacities/sku-daily", response_model=UpdatedCountOut, summary="批量设置 SKU 日产能"
)
def admin_upsert_sku_daily_capacities(
    payload: SkuDailyCapacityUpsertIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> UpdatedCountOut:
    with db.begin():
        updated = capacity_service.upsert_sku_daily_capacities(
            db,
            date_from=payload.date_from,
            date_to=payload.date_to,
            sku_id=payload.sku_id,
            fulfillment=payload.fulfillment,
            total_quantity=payload.total_quantity,
            is_closed=payload.is_closed,
            reason=payload.reason,
        )
    return UpdatedCountOut(updated=updated)


@router.get(
    "/capacities/sku-daily",
    response_model=list[SkuDailyCapacityOut],
    summary="查看 SKU 日产能",
)
def admin_list_sku_daily_capacities(
    date_from: str = Query(..., alias="dateFrom"),
    date_to: str = Query(..., alias="dateTo"),
    sku_id: str | None = Query(default=None, alias="skuId"),
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[SkuDailyCapacityOut]:
    return capacity_service.list_sku_daily_capacities(
        db, date_from=date_from, date_to=date_to, sku_id=sku_id
    )


@router.put("/inventory/{sku_id}", response_model=InventoryOut, summary="设置 SKU 可售库存")
def admin_set_inventory(
    sku_id: str,
    payload: InventoryUpsertIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> InventoryOut:
    with db.begin():
        return capacity_service.set_inventory_stock(
            db, sku_id=sku_id, stock_quantity=payload.stock_quantity
        )


@router.get("/inventory/{sku_id}", response_model=InventoryOut, summary="查看 SKU 库存")
def admin_get_inventory(
    sku_id: str,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> InventoryOut:
    return capacity_service.get_inventory(db, sku_id)


# ----------------------------- 订单 -----------------------------


@router.get(
    "/orders",
    response_model=AdminOrderListOut,
    response_model_exclude_none=True,
    summary="后台订单列表",
)
def admin_list_orders(
    channel: str | None = Query(default=None),
    fulfillment: str | None = Query(default=None),
    payment_status: str | None = Query(default=None, alias="paymentStatus"),
    production_status: str | None = Query(default=None, alias="productionStatus"),
    fulfillment_status: str | None = Query(default=None, alias="fulfillmentStatus"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminOrderListOut:
    return service.admin_list_orders(
        db,
        channel=channel,
        fulfillment=fulfillment,
        payment_status=payment_status,
        production_status=production_status,
        fulfillment_status=fulfillment_status,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/orders/{order_no}",
    response_model=AdminOrderOut,
    response_model_exclude_none=True,
    summary="后台订单详情",
)
def admin_get_order(
    order_no: str,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminOrderOut:
    return service.admin_get_order(db, order_no)


@router.post(
    "/orders/{order_no}/transition",
    response_model=AdminOrderOut,
    response_model_exclude_none=True,
    summary="后台推进制作/履约状态（受合法转换表约束）",
)
def admin_transition_order(
    order_no: str,
    payload: OrderTransitionIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminOrderOut:
    return service.admin_transition_order(
        db, order_no=order_no, payload=payload, admin_username=admin.username
    )


@router.post(
    "/orders/{order_no}/refund",
    response_model=RefundProcessOut,
    summary="处理待退款单（仅开发/测试环境模拟退款）",
)
def admin_process_refund(
    order_no: str,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> RefundProcessOut:
    result = service.admin_process_refund(db, order_no=order_no)
    return RefundProcessOut(result=result, order_no=order_no)
