from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import CurrentAdmin, get_current_admin, get_db
from app.modules.admin import service
from app.modules.admin.schemas import (
    AdminLoginIn,
    AdminProfileOut,
    AdminTokenOut,
    CategoryCreateIn,
    CategoryUpdateIn,
    CustomizationOptionIn,
    ProductCreateIn,
    ProductImageOrderIn,
    ProductImageUpdateIn,
    ProductUpdateIn,
    RefundProcessOut,
    SkuCreateIn,
    SkuUpdateIn,
    UpdatedCountOut,
)
from app.modules.catalog import admin_service as catalog_admin
from app.modules.catalog.schemas import (
    AdminCategoryOut,
    AdminProductImageOut,
    AdminProductOut,
    CustomizationOptionOut,
)
from app.modules.inventory_or_capacity import service as capacity_service
from app.modules.inventory_or_capacity import settings_service
from app.modules.inventory_or_capacity.schemas import (
    InventoryOut,
    InventoryUpsertIn,
    SkuDailyCapacityOut,
    SkuDailyCapacityUpsertIn,
    SlotCapacityOut,
    SlotCapacityUpsertIn,
)
from app.modules.inventory_or_capacity.settings_schemas import (
    AdminDeliveryRegionOut,
    AdminExpressSettingsOut,
    AdminPromotionOut,
    AdminStoreOut,
    CancellationSettingsOut,
    CancellationSettingsUpdateIn,
    DeliveryRegionCreateIn,
    DeliveryRegionUpdateIn,
    ExpressSettingsUpdateIn,
    PromotionUpdateIn,
    StoreUpdateIn,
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


# ----------------------------- 分类 -----------------------------


@router.get(
    "/categories",
    response_model=list[AdminCategoryOut],
    summary="后台分类列表（含停用分类与商品数）",
)
def admin_categories(
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[AdminCategoryOut]:
    return catalog_admin.admin_list_categories(db)


@router.post(
    "/categories",
    response_model=AdminCategoryOut,
    status_code=201,
    summary="新建分类",
)
def admin_create_category(
    payload: CategoryCreateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminCategoryOut:
    return catalog_admin.create_category(db, payload)


@router.patch(
    "/categories/{category_id}",
    response_model=AdminCategoryOut,
    summary="修改分类名称/描述/排序/启用状态",
)
def admin_update_category(
    category_id: str,
    payload: CategoryUpdateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminCategoryOut:
    return catalog_admin.update_category(db, category_id, payload)


# ----------------------------- 商品 -----------------------------


@router.get(
    "/products",
    response_model=list[AdminProductOut],
    response_model_exclude_none=True,
    summary="后台商品列表（含下架商品与后台管理字段）",
)
def admin_products(
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[AdminProductOut]:
    return service.admin_list_products(db)


@router.post(
    "/products",
    response_model=AdminProductOut,
    response_model_exclude_none=True,
    status_code=201,
    summary="新建商品（默认下架草稿，可带初始 SKU）",
)
def admin_create_product(
    payload: ProductCreateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminProductOut:
    return catalog_admin.create_product(db, payload)


@router.patch(
    "/products/{product_id}",
    response_model=AdminProductOut,
    response_model_exclude_none=True,
    summary="修改商品信息/分类/配料/亮点/排序/上下架/销售通道",
)
def admin_update_product(
    product_id: str,
    payload: ProductUpdateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminProductOut:
    return service.update_product(db, product_id, payload)


@router.post(
    "/products/{product_id}/skus",
    response_model=AdminProductOut,
    response_model_exclude_none=True,
    status_code=201,
    summary="为商品新增 SKU（可同时创建初始库存）",
)
def admin_create_sku(
    product_id: str,
    payload: SkuCreateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminProductOut:
    return catalog_admin.create_sku(db, product_id, payload)


@router.patch(
    "/skus/{sku_id}",
    response_model=AdminProductOut,
    response_model_exclude_none=True,
    summary="修改 SKU 编码/规格/价格/限购/履约方式/上下架/库存管理",
)
def admin_update_sku(
    sku_id: str,
    payload: SkuUpdateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminProductOut:
    return service.update_sku(db, sku_id, payload)


# ----------------------------- 定制项 -----------------------------


@router.get(
    "/skus/{sku_id}/customizations",
    response_model=list[CustomizationOptionOut],
    response_model_exclude_none=True,
    summary="读取 SKU 有序定制项定义",
)
def admin_get_customizations(
    sku_id: str,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[CustomizationOptionOut]:
    return catalog_admin.get_sku_customizations(db, sku_id)


@router.put(
    "/skus/{sku_id}/customizations",
    response_model=list[CustomizationOptionOut],
    response_model_exclude_none=True,
    summary="整组校验并保存 SKU 有序定制项列表",
)
def admin_replace_customizations(
    sku_id: str,
    payload: list[CustomizationOptionIn],
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[CustomizationOptionOut]:
    return catalog_admin.replace_sku_customizations(db, sku_id, payload)


# ----------------------------- 商品图片 -----------------------------


@router.get(
    "/products/{product_id}/images",
    response_model=list[AdminProductImageOut],
    summary="后台商品图片列表（仅当前展示图片）",
)
def admin_list_product_images(
    product_id: str,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[AdminProductImageOut]:
    return catalog_admin.list_product_images(db, product_id)


@router.post(
    "/products/{product_id}/images",
    response_model=AdminProductImageOut,
    status_code=201,
    summary="上传商品图片（multipart: file / altText / isPrimary）",
)
def admin_upload_product_image(
    product_id: str,
    file: UploadFile = File(...),
    alt_text: str | None = Form(default=None, alias="altText", max_length=255),
    is_primary: bool | None = Form(default=None, alias="isPrimary"),
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminProductImageOut:
    return catalog_admin.upload_product_image(
        db, product_id, file, alt_text=alt_text, is_primary=is_primary
    )


@router.put(
    "/products/{product_id}/images/order",
    response_model=list[AdminProductImageOut],
    summary="整组重排商品图片（imageIds 必须为当前全部展示图片）",
)
def admin_reorder_product_images(
    product_id: str,
    payload: ProductImageOrderIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[AdminProductImageOut]:
    return catalog_admin.reorder_product_images(db, product_id, payload.image_ids)


@router.patch(
    "/products/{product_id}/images/{image_id}",
    response_model=AdminProductImageOut,
    summary="修改图片说明/排序/主图标记",
)
def admin_update_product_image(
    product_id: str,
    image_id: int,
    payload: ProductImageUpdateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminProductImageOut:
    return catalog_admin.update_product_image(db, product_id, image_id, payload)


@router.delete(
    "/products/{product_id}/images/{image_id}",
    response_model=AdminProductOut,
    response_model_exclude_none=True,
    summary="从商品展示移除图片（保留文件以兼容历史订单 URL）",
)
def admin_remove_product_image(
    product_id: str,
    image_id: int,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminProductOut:
    return catalog_admin.remove_product_image(db, product_id, image_id)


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


# ----------------------------- 经营设置 -----------------------------


@router.get(
    "/settings/store",
    response_model=AdminStoreOut,
    summary="查看默认门店设置",
)
def admin_get_store_settings(
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminStoreOut:
    return settings_service.get_store_settings(db)


@router.patch(
    "/settings/store",
    response_model=AdminStoreOut,
    summary="修改默认门店名称/地址/营业时间/电话/店休说明",
)
def admin_update_store_settings(
    payload: StoreUpdateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminStoreOut:
    return settings_service.update_store_settings(db, payload)


@router.get(
    "/settings/delivery-regions",
    response_model=list[AdminDeliveryRegionOut],
    summary="查看全部配送片区（含停用）",
)
def admin_list_delivery_regions(
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[AdminDeliveryRegionOut]:
    return settings_service.list_delivery_regions(db)


@router.post(
    "/settings/delivery-regions",
    response_model=AdminDeliveryRegionOut,
    status_code=201,
    summary="新建配送片区（id 创建后不可修改）",
)
def admin_create_delivery_region(
    payload: DeliveryRegionCreateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminDeliveryRegionOut:
    return settings_service.create_delivery_region(db, payload)


@router.patch(
    "/settings/delivery-regions/{region_id}",
    response_model=AdminDeliveryRegionOut,
    summary="修改配送片区名称/说明/运费/容量扣减/排序/启用状态",
)
def admin_update_delivery_region(
    region_id: str,
    payload: DeliveryRegionUpdateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminDeliveryRegionOut:
    return settings_service.update_delivery_region(db, region_id, payload)


@router.get(
    "/settings/express",
    response_model=AdminExpressSettingsOut,
    summary="查看全国快递运费/说明/启用省份",
)
def admin_get_express_settings(
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminExpressSettingsOut:
    return settings_service.get_express_settings(db)


@router.patch(
    "/settings/express",
    response_model=AdminExpressSettingsOut,
    summary="修改全国快递运费/说明/启用省份",
)
def admin_update_express_settings(
    payload: ExpressSettingsUpdateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminExpressSettingsOut:
    return settings_service.update_express_settings(db, payload)


@router.get(
    "/settings/promotions",
    response_model=list[AdminPromotionOut],
    summary="查看各销售通道自动满减规则（含停用）",
)
def admin_list_promotions(
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[AdminPromotionOut]:
    return settings_service.list_promotion_rules(db)


@router.patch(
    "/settings/promotions/{channel}",
    response_model=AdminPromotionOut,
    summary="修改指定通道满减文案/门槛/优惠金额/启用状态",
)
def admin_update_promotion(
    channel: str,
    payload: PromotionUpdateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminPromotionOut:
    return settings_service.update_promotion_rule(db, channel, payload)


@router.get(
    "/settings/cancellation",
    response_model=CancellationSettingsOut,
    summary="查看公共取消与退款说明",
)
def admin_get_cancellation_settings(
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> CancellationSettingsOut:
    return settings_service.get_cancellation_settings(db)


@router.patch(
    "/settings/cancellation",
    response_model=CancellationSettingsOut,
    summary="修改公共取消与退款说明（新订单保存新说明快照）",
)
def admin_update_cancellation_settings(
    payload: CancellationSettingsUpdateIn,
    admin: CurrentAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> CancellationSettingsOut:
    return settings_service.update_cancellation_settings(db, payload)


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
