"""集中导入全部 ORM 模型，供 Alembic 与测试注册元数据。"""

from app.core.db import Base
from app.modules.admin.models import AdminUser
from app.modules.catalog.models import (
    Category,
    CustomizationChoice,
    CustomizationOption,
    Product,
    ProductChannel,
    ProductImage,
    ProductSku,
    SkuFulfillment,
)
from app.modules.customers.models import Customer, CustomerAddress
from app.modules.inventory_or_capacity.models import (
    BusinessCalendar,
    CalendarException,
    DeliveryRegion,
    FulfillmentMethod,
    Inventory,
    PromotionRule,
    Setting,
    ShippingProvince,
    SkuDailyCapacity,
    SlotCapacity,
    SlotTemplate,
    Store,
)
from app.modules.orders.models import (
    IdempotencyRecord,
    Order,
    OrderAddress,
    OrderEvent,
    OrderLine,
    OrderLineCustomization,
    ResourceReservation,
)
from app.modules.payments.models import Payment, PaymentEvent, Refund

__all__ = [
    "Base",
    "AdminUser",
    "Category",
    "CustomizationChoice",
    "CustomizationOption",
    "Product",
    "ProductChannel",
    "ProductImage",
    "ProductSku",
    "SkuFulfillment",
    "Customer",
    "CustomerAddress",
    "BusinessCalendar",
    "CalendarException",
    "DeliveryRegion",
    "FulfillmentMethod",
    "Inventory",
    "PromotionRule",
    "Setting",
    "ShippingProvince",
    "SkuDailyCapacity",
    "SlotCapacity",
    "SlotTemplate",
    "Store",
    "IdempotencyRecord",
    "Order",
    "OrderAddress",
    "OrderEvent",
    "OrderLine",
    "OrderLineCustomization",
    "ResourceReservation",
    "Payment",
    "PaymentEvent",
    "Refund",
]
