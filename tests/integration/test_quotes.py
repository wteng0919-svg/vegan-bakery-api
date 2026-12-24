from __future__ import annotations

import copy
from datetime import date

from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.modules.catalog.models import CustomizationOption
from app.modules.inventory_or_capacity.models import SkuDailyCapacity, SlotCapacity
from app.modules.orders.models import Order
from tests.constants import (
    DELIVERY_SLOT,
    EXPRESS_SLOT,
    PICKUP_SLOT,
    PICKUP_SLOT_ALT,
)
from tests.helpers import express_draft, local_delivery_draft, pickup_draft


def _quote(client, draft):
    return client.post("/api/v1/checkout/quote", json=draft)


def test_quote_recalculates_server_side_and_ignores_tampered_fields(client):
    clean = pickup_draft(
        slot_id=PICKUP_SLOT,
        quantity=2,
        customizations={
            "plaque": "小满 生日快乐",
            "candles": "star",
            "card": "愿你新岁有光",
            "note": "",
        },
        client_request_id="quote-clean",
    )
    response = _quote(client, clean)
    assert response.status_code == 200, response.text
    quote = response.json()
    assert quote["channel"] == "local"
    assert quote["fulfillment"] == "pickup"
    assert quote["itemCount"] == 2
    assert quote["itemsSubtotalCents"] == 48200
    assert quote["customizationTotalCents"] == 600
    assert quote["shippingFeeCents"] == 0
    assert quote["shippingLabel"] == "到店自取 · 免配送费"
    assert quote["discountCents"] == 2000
    assert quote["discountLabel"] == "西安鲜作满 ¥268 减 ¥20"
    assert quote["promotionProgress"] == {
        "label": "西安鲜作满 ¥268 减 ¥20",
        "thresholdCents": 26800,
        "discountCents": 2000,
        "remainingCents": 0,
        "unlocked": True,
    }
    assert quote["totalCents"] == 46200
    assert quote["eligible"] is True
    assert quote["issues"] == []
    assert quote["computedAt"].endswith("Z")
    line = quote["lines"][0]
    assert line["skuId"] == "berry-6in"
    assert line["basePriceCents"] == 23800
    assert line["unitPriceCents"] == 24100
    assert line["lineTotalCents"] == 48200
    assert [c["optionId"] for c in line["customizations"]] == ["plaque", "candles", "card"]
    assert "蜡烛搭配：星星蜡烛 · 6 支（+¥3）" in line["customSummary"]

    # 篡改前端金额、状态等字段必须完全被忽略
    tampered = copy.deepcopy(clean)
    tampered.update(
        {
            "totalCents": 1,
            "itemsSubtotalCents": 1,
            "customizationTotalCents": 0,
            "shippingFeeCents": 99999,
            "discountCents": 99999,
            "discountLabel": "tampered",
            "paymentStatus": "paid",
            "productionStatus": "ready",
            "fulfillmentStatus": "shipped",
            "eligible": True,
        }
    )
    tampered["items"][0].update(
        {
            "priceCents": 1,
            "basePriceCents": 1,
            "unitPriceCents": 1,
            "lineTotalCents": 1,
            "productName": "假商品",
            "maxPerOrder": 999,
        }
    )
    tampered_response = _quote(client, tampered)
    assert tampered_response.status_code == 200
    tampered_quote = tampered_response.json()
    assert tampered_quote["totalCents"] == 46200
    assert tampered_quote["itemsSubtotalCents"] == 48200
    assert tampered_quote["lines"][0]["productName"] == "莓好时光"
    assert tampered_quote["lines"][0]["unitPriceCents"] == 24100
    assert tampered_quote == quote

    # 报价不占容量、不生成订单
    with SessionLocal() as session:
        assert session.scalar(select(func.count(Order.id))) == 0
        slot_row = session.scalar(
            select(SlotCapacity).where(
                SlotCapacity.slot_date == date(2026, 6, 18),
                SlotCapacity.fulfillment == "pickup",
                SlotCapacity.start_time == "11:00",
            )
        )
        assert slot_row.reserved_quantity == 0
        assert slot_row.confirmed_quantity == 0
        daily = session.scalar(
            select(SkuDailyCapacity).where(
                SkuDailyCapacity.capacity_date == date(2026, 6, 18),
                SkuDailyCapacity.sku_id == "berry-6in",
                SkuDailyCapacity.fulfillment == "pickup",
            )
        )
        assert daily.reserved_quantity == 0


def test_quote_empty_cart(client):
    draft = pickup_draft(slot_id=PICKUP_SLOT, client_request_id=None)
    draft["items"] = []
    response = _quote(client, draft)
    assert response.status_code == 200
    quote = response.json()
    assert quote["eligible"] is False
    assert quote["itemCount"] == 0
    assert quote["totalCents"] == 0
    assert [i["code"] for i in quote["issues"]] == ["CART_EMPTY"]
    assert quote["issues"][0]["field"] == "cart"


def test_quote_customization_validation_and_required_option(client):
    draft = pickup_draft(
        slot_id=PICKUP_SLOT,
        quantity=1,
        customizations={
            "plaque": "一二三四五六七八九十十一十二",
            "candles": "fireworks",
            "card": "",
        },
        client_request_id=None,
    )
    response = _quote(client, draft)
    assert response.status_code == 200
    quote = response.json()
    assert quote["eligible"] is False
    issues = quote["issues"]
    codes = [i["code"] for i in issues]
    assert codes.count("CUSTOMIZATION_INVALID") == 2
    plaque_issue = next(i for i in issues if i["field"] == "custom:berry-6in:plaque")
    assert "生日牌文字最多 12 个字" in plaque_issue["message"]
    assert plaque_issue["skuId"] == "berry-6in"
    candles_issue = next(i for i in issues if i["field"] == "custom:berry-6in:candles")
    assert "蜡烛搭配的选项无效，请重新选择" in candles_issue["message"]
    # 非法选项按默认值计价
    assert quote["lines"][0]["unitPriceCents"] == 23800

    # 必填项：把柠檬云朵的 packaging 选项设为必填
    with SessionLocal() as session:
        option = session.scalar(
            select(CustomizationOption).where(
                CustomizationOption.sku_id == "lemon-cup",
                CustomizationOption.option_key == "packaging",
            )
        )
        option.required = True
        session.commit()
    lemon_draft = pickup_draft(
        slot_id=PICKUP_SLOT,
        sku_id="lemon-cup",
        quantity=1,
        customizations={"packaging": "", "card": "", "note": ""},
        client_request_id=None,
    )
    required_quote = _quote(client, lemon_draft).json()
    required_issue = next(
        i for i in required_quote["issues"] if i["code"] == "CUSTOMIZATION_INVALID"
    )
    assert required_issue["field"] == "custom:lemon-cup:packaging"
    assert "请选择包装方式" in required_issue["message"]
    assert required_quote["eligible"] is False


def test_quote_price_delta_and_quantity_limit(client):
    delta_quote = _quote(
        client,
        pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=1,
            customizations={"candles": "star"},
            client_request_id=None,
        ),
    ).json()
    assert delta_quote["eligible"] is True
    assert delta_quote["itemsSubtotalCents"] == 24100
    assert delta_quote["customizationTotalCents"] == 300
    assert delta_quote["totalCents"] == 24100

    over = _quote(
        client,
        pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=3,
            customizations={"candles": "classic"},
            client_request_id=None,
        ),
    ).json()
    limit_issues = [i for i in over["issues"] if i["code"] == "QUANTITY_LIMIT"]
    assert len(limit_issues) == 1
    assert limit_issues[0]["field"] == "quantity:berry-6in"
    assert "每单限购 2 件" in limit_issues[0]["message"]
    assert over["lines"][0]["quantity"] == 2
    assert over["eligible"] is False

    cumulative_draft = pickup_draft(
        slot_id=PICKUP_SLOT,
        quantity=2,
        customizations={"plaque": "A"},
        client_request_id=None,
    )
    cumulative_draft["items"].append(
        {"skuId": "berry-6in", "quantity": 1, "customizations": {"plaque": "B"}}
    )
    cumulative = _quote(client, cumulative_draft).json()
    assert any(i["code"] == "QUANTITY_LIMIT" for i in cumulative["issues"])
    assert cumulative["eligible"] is False


def test_quote_channel_and_fulfillment_rules(client, admin_headers):
    channel_mismatch = _quote(
        client,
        pickup_draft(slot_id=PICKUP_SLOT, sku_id="loaf-whole", client_request_id=None),
    ).json()
    assert [i["code"] for i in channel_mismatch["issues"]] == ["ITEM_CHANNEL_MISMATCH"]
    assert channel_mismatch["issues"][0]["field"] == "item:loaf-whole"
    assert "可可香蕉磅蛋糕" in channel_mismatch["issues"][0]["message"]
    assert channel_mismatch["eligible"] is False

    invalid_fulfillment = _quote(
        client,
        pickup_draft(
            slot_id=PICKUP_SLOT,
            client_request_id=None,
            fulfillment="express",
        ),
    ).json()
    codes = [i["code"] for i in invalid_fulfillment["issues"]]
    assert "FULFILLMENT_INVALID" in codes
    assert "ITEM_FULFILLMENT_MISMATCH" in codes
    fulfillment_issue = next(i for i in invalid_fulfillment["issues"] if i["code"] == "FULFILLMENT_INVALID")
    assert fulfillment_issue["field"] == "fulfillment"

    # 后台把莓好时光 SKU 改为仅支持自取后，同城配送报价应报 ITEM_FULFILLMENT_MISMATCH
    patch = client.patch(
        "/api/v1/admin/skus/berry-6in",
        json={"fulfillments": ["pickup"]},
        headers=admin_headers,
    )
    assert patch.status_code == 200, patch.text
    fulfillment_mismatch = _quote(
        client,
        local_delivery_draft(
            slot_id=DELIVERY_SLOT,
            sku_id="berry-6in",
            quantity=1,
            client_request_id=None,
        ),
    ).json()
    assert [i["code"] for i in fulfillment_mismatch["issues"]] == ["ITEM_FULFILLMENT_MISMATCH"]
    assert fulfillment_mismatch["issues"][0]["field"] == "item:berry-6in"


def test_quote_region_shipping_fee_and_promotion(client):
    missing_region = local_delivery_draft(
        slot_id=DELIVERY_SLOT, sku_id="forest-6in", quantity=1, client_request_id=None
    )
    missing_region.pop("regionId")
    missing_region["address"] = {"detail": "演示路 18 号 2 单元 302 室"}
    quote = _quote(client, missing_region).json()
    assert [i["code"] for i in quote["issues"]] == ["REGION_REQUIRED"]
    assert quote["issues"][0]["field"] == "regionId"
    assert quote["shippingLabel"] == "选择演示片区后计算"
    assert quote["eligible"] is False

    bad_region = local_delivery_draft(
        slot_id=DELIVERY_SLOT,
        sku_id="forest-6in",
        region_id="mars",
        client_request_id=None,
    )
    bad_quote = _quote(client, bad_region).json()
    assert [i["code"] for i in bad_quote["issues"]] == ["REGION_INVALID"]
    assert bad_quote["issues"][0]["field"] == "regionId"
    assert bad_quote["shippingLabel"] == "演示片区无效"

    near_quote = _quote(
        client,
        local_delivery_draft(
            slot_id=DELIVERY_SLOT,
            sku_id="forest-6in",
            quantity=1,
            region_id="near",
            client_request_id=None,
        ),
    ).json()
    assert near_quote["eligible"] is True
    assert near_quote["shippingFeeCents"] == 600
    assert near_quote["shippingLabel"] == "演示片区 · 近程配送费"
    assert near_quote["discountCents"] == 0
    assert near_quote["discountLabel"] is None
    assert near_quote["promotionProgress"]["remainingCents"] == 1000
    assert near_quote["promotionProgress"]["unlocked"] is False
    assert near_quote["totalCents"] == 26400

    south_quote = _quote(
        client,
        local_delivery_draft(
            slot_id=DELIVERY_SLOT,
            sku_id="forest-6in",
            quantity=2,
            region_id="south",
            client_request_id=None,
        ),
    ).json()
    assert south_quote["eligible"] is True
    assert south_quote["itemsSubtotalCents"] == 51600
    assert south_quote["shippingFeeCents"] == 1000
    assert south_quote["shippingLabel"] == "演示片区 · 城南配送费"
    assert south_quote["discountCents"] == 2000
    assert south_quote["discountLabel"] == "西安鲜作满 ¥268 减 ¥20"
    assert south_quote["promotionProgress"]["unlocked"] is True
    assert south_quote["totalCents"] == 50600


def test_quote_express_shipping_fee_discount_and_inventory(client):
    quote = _quote(
        client,
        express_draft(
            slot_id=EXPRESS_SLOT,
            quantity=3,
            customizations={"packaging": "gift"},
            client_request_id=None,
        ),
    ).json()
    assert quote["eligible"] is True, quote["issues"]
    assert quote["itemsSubtotalCents"] == 18300
    assert quote["customizationTotalCents"] == 900
    assert quote["shippingFeeCents"] == 1200
    assert quote["shippingLabel"] == "全国快递模拟运费"
    assert quote["discountCents"] == 1000
    assert quote["discountLabel"] == "全国寄送满 ¥120 减 ¥10"
    assert quote["promotionProgress"] == {
        "label": "全国寄送满 ¥120 减 ¥10",
        "thresholdCents": 12000,
        "discountCents": 1000,
        "remainingCents": 0,
        "unlocked": True,
    }
    assert quote["totalCents"] == 18500
    assert quote["lines"][0]["unitPriceCents"] == 6100

    small = _quote(
        client,
        express_draft(slot_id=EXPRESS_SLOT, quantity=1, client_request_id=None),
    ).json()
    assert small["eligible"] is True
    assert small["discountCents"] == 0
    assert small["discountLabel"] is None
    assert small["promotionProgress"]["remainingCents"] == 6200
    assert small["promotionProgress"]["unlocked"] is False
    assert small["totalCents"] == 7000


def test_quote_slot_validation_and_real_capacity_feedback(client, admin_headers):
    no_slot = pickup_draft(client_request_id=None)
    no_slot.pop("slotId")
    quote = _quote(client, no_slot).json()
    slot_issue = next(i for i in quote["issues"] if i["code"] == "SLOT_REQUIRED")
    assert slot_issue["field"] == "slot"
    assert slot_issue["message"] == "请选择预约日期与时段"

    express_no_slot = express_draft(client_request_id=None)
    express_no_slot.pop("slotId")
    express_quote = _quote(client, express_no_slot).json()
    assert next(i for i in express_quote["issues"] if i["code"] == "SLOT_REQUIRED")["message"] == "请选择预计发货日"

    invalid = _quote(
        client, pickup_draft(slot_id="2026-06-18_9999", client_request_id=None)
    ).json()
    assert [i["code"] for i in invalid["issues"]] == ["SLOT_INVALID"]
    assert invalid["issues"][0]["field"] == "slot"

    monday = _quote(
        client, pickup_draft(slot_id="2026-06-22_1100", client_request_id=None)
    ).json()
    monday_issue = monday["issues"][0]
    assert monday_issue["code"] == "SLOT_UNAVAILABLE"
    assert "周一店休（演示）" in monday_issue["message"]

    # 容量改为 1：数量 2 时报余量不足
    update = client.put(
        "/api/v1/admin/capacities/slots",
        headers=admin_headers,
        json={
            "dateFrom": "2026-06-18",
            "dateTo": "2026-06-18",
            "fulfillment": "pickup",
            "startTime": "11:00",
            "endTime": "12:00",
            "capacity": 1,
        },
    )
    assert update.status_code == 200, update.text
    assert update.json() == {"updated": 1}

    insufficient = _quote(
        client,
        pickup_draft(slot_id=PICKUP_SLOT, quantity=2, client_request_id=None),
    ).json()
    assert [i["code"] for i in insufficient["issues"]] == ["SLOT_UNAVAILABLE"]
    assert "余量不足" in insufficient["issues"][0]["message"]

    client.put(
        "/api/v1/admin/capacities/slots",
        headers=admin_headers,
        json={
            "dateFrom": "2026-06-18",
            "dateTo": "2026-06-18",
            "fulfillment": "pickup",
            "startTime": "11:00",
            "endTime": "12:00",
            "capacity": 0,
        },
    )
    full = _quote(
        client,
        pickup_draft(slot_id=PICKUP_SLOT, quantity=1, client_request_id=None),
    ).json()
    assert [i["code"] for i in full["issues"]] == ["SLOT_UNAVAILABLE"]
    assert full["issues"][0]["message"] == "所选时段已约满，请选择其他时段"


def test_quote_unknown_or_inactive_sku(client, admin_headers):
    ghost = _quote(
        client, pickup_draft(slot_id=PICKUP_SLOT, sku_id="ghost-sku", client_request_id=None)
    ).json()
    ghost_issue = ghost["issues"][0]
    assert ghost_issue["code"] == "ITEM_UNAVAILABLE"
    assert ghost_issue["field"] == "item:ghost-sku"
    assert ghost_issue["skuId"] == "ghost-sku"
    assert ghost["lines"] == []

    deactivate = client.patch(
        "/api/v1/admin/skus/berry-6in",
        json={"isActive": False},
        headers=admin_headers,
    )
    assert deactivate.status_code == 200
    inactive = _quote(
        client,
        pickup_draft(slot_id=PICKUP_SLOT_ALT, sku_id="berry-6in", client_request_id=None),
    ).json()
    assert inactive["issues"][0]["code"] == "ITEM_UNAVAILABLE"
    assert inactive["eligible"] is False
