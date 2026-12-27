from __future__ import annotations

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.modules.inventory_or_capacity.models import PromotionRule, Setting, Store
from app.seed import demo_data
from tests.constants import DELIVERY_SLOT, EXPRESS_SLOT, PICKUP_SLOT, PICKUP_SLOT_ALT
from tests.helpers import (
    create_order,
    express_draft,
    local_delivery_draft,
    pickup_draft,
)


def test_checkout_options_public_contract_matches_database(client, guest):
    response = client.get("/api/v1/checkout/options")
    assert response.status_code == 200, response.text
    options = response.json()
    assert set(options) == {
        "store",
        "deliveryRegions",
        "express",
        "promotions",
        "booking",
        "cancellation",
    }

    assert options["store"] == {
        "id": "xian-demo-store",
        "name": "素屿·暖焙 西安演示店",
        "address": "西安市 · 演示街区 1 号（虚构地址，非真实门店）",
        "hours": "10:00–19:00（演示）",
        "phone": "029-0000 0000（演示占位）",
        "closedNote": "每周一店休（演示）",
    }
    assert set(options["store"]) == {"id", "name", "address", "hours", "phone", "closedNote"}

    assert options["deliveryRegions"] == [
        {
            "id": "near",
            "name": "演示片区 · 近程",
            "shortName": "近程演示片区",
            "description": "门店周边虚构范围（演示，非真实配送范围）",
            "feeCents": 600,
            "sortOrder": 1,
        },
        {
            "id": "south",
            "name": "演示片区 · 城南",
            "shortName": "城南演示片区",
            "description": "虚构演示片区，仅用于展示不同运费与时段余量",
            "feeCents": 1000,
            "sortOrder": 2,
        },
        {
            "id": "north",
            "name": "演示片区 · 城北",
            "shortName": "城北演示片区",
            "description": "虚构演示片区，仅用于展示不同运费与时段余量",
            "feeCents": 1500,
            "sortOrder": 3,
        },
    ]
    for region in options["deliveryRegions"]:
        assert set(region) == {
            "id",
            "name",
            "shortName",
            "description",
            "feeCents",
            "sortOrder",
        }
        assert "capacityReduction" not in region

    express = options["express"]
    assert set(express) == {
        "shippingFeeCents",
        "shippingLabel",
        "shipNote",
        "provinces",
    }
    assert express["shippingFeeCents"] == 1200
    assert express["shippingLabel"] == "全国快递模拟运费"
    assert "预计发货日" in express["shipNote"]
    assert len(express["provinces"]) == len(demo_data.EXPRESS_PROVINCES) == 31
    assert express["provinces"] == demo_data.EXPRESS_PROVINCES

    assert options["promotions"] == [
        {
            "channel": "local",
            "label": "西安鲜作满 ¥268 减 ¥20",
            "thresholdCents": 26800,
            "discountCents": 2000,
        },
        {
            "channel": "express",
            "label": "全国寄送满 ¥120 减 ¥10",
            "thresholdCents": 12000,
            "discountCents": 1000,
        },
    ]
    settings = get_settings()
    assert options["booking"] == {
        "windowDays": 7,
        "reservationMinutes": settings.order_reservation_minutes,
        "timezone": settings.timezone,
    }
    assert options["cancellation"] == {
        "short": demo_data.CANCEL_POLICY_SHORT,
        "full": demo_data.CANCEL_POLICY_FULL,
    }
    with SessionLocal() as session:
        store = session.get(Store, "xian-demo-store")
        assert store is not None
        assert options["store"]["name"] == store.name
        assert options["store"]["closedNote"] == store.closed_note
        short_setting = session.get(Setting, "cancel_policy_short")
        full_setting = session.get(Setting, "cancel_policy_full")
        assert short_setting is not None and short_setting.value == options["cancellation"]["short"]
        assert full_setting is not None and full_setting.value == options["cancellation"]["full"]

    # 下单快照与公共配置使用同一份门店与取消说明
    order = create_order(
        client,
        guest,
        pickup_draft(
            slot_id=PICKUP_SLOT,
            customizations={"candles": "classic"},
            client_request_id="options-contract-order",
        ),
    )
    assert order.status_code == 201, order.text
    body = order.json()
    assert body["fulfillmentInfo"]["storeName"] == options["store"]["name"]
    assert body["fulfillmentInfo"]["storeAddress"] == options["store"]["address"]
    assert body["cancelPolicy"] == options["cancellation"]["full"]
    assert body["reservationExpiresAt"].endswith("Z")


def test_admin_settings_authorization_and_validation(client, guest, admin_headers):
    settings_calls = [
        ("GET", "/api/v1/admin/settings/store", None),
        ("PATCH", "/api/v1/admin/settings/store", {"name": "越权"}),
        ("GET", "/api/v1/admin/settings/delivery-regions", None),
        (
            "POST",
            "/api/v1/admin/settings/delivery-regions",
            {
                "id": "guest-region",
                "name": "越权片区",
                "shortName": "越权",
                "feeCents": 100,
            },
        ),
        ("PATCH", "/api/v1/admin/settings/delivery-regions/near", {"feeCents": 1}),
        ("GET", "/api/v1/admin/settings/express", None),
        ("PATCH", "/api/v1/admin/settings/express", {"shippingFeeCents": 1}),
        ("GET", "/api/v1/admin/settings/promotions", None),
        ("PATCH", "/api/v1/admin/settings/promotions/local", {"discountCents": 1}),
        ("GET", "/api/v1/admin/settings/cancellation", None),
        ("PATCH", "/api/v1/admin/settings/cancellation", {"short": "越权"}),
    ]
    for method, path, payload in settings_calls:
        anonymous = client.request(method, path, json=payload)
        assert anonymous.status_code == 401, (method, path, anonymous.text)
        assert anonymous.json()["code"] == "UNAUTHORIZED"
        as_guest = client.request(method, path, headers=guest["headers"], json=payload)
        assert as_guest.status_code in (401, 403), (method, path, as_guest.text)
        assert as_guest.json()["code"] in ("UNAUTHORIZED", "FORBIDDEN")

    # 无效参数统一 422 / 409 / 404，不留下部分写入
    invalid_store_empty = client.patch(
        "/api/v1/admin/settings/store", headers=admin_headers, json={"name": "   "}
    )
    assert invalid_store_empty.status_code == 422
    invalid_store_long = client.patch(
        "/api/v1/admin/settings/store", headers=admin_headers, json={"name": "店" * 129}
    )
    assert invalid_store_long.status_code == 422
    invalid_store_extra = client.patch(
        "/api/v1/admin/settings/store",
        headers=admin_headers,
        json={"id": "hacked-store"},
    )
    assert invalid_store_extra.status_code == 422

    negative_fee = client.patch(
        "/api/v1/admin/settings/delivery-regions/near",
        headers=admin_headers,
        json={"feeCents": -1},
    )
    assert negative_fee.status_code == 422
    assert negative_fee.json()["code"] == "VALIDATION_ERROR"
    negative_reduction = client.patch(
        "/api/v1/admin/settings/delivery-regions/near",
        headers=admin_headers,
        json={"capacityReduction": -1},
    )
    assert negative_reduction.status_code == 422
    absurd_reduction = client.patch(
        "/api/v1/admin/settings/delivery-regions/near",
        headers=admin_headers,
        json={"capacityReduction": 1001},
    )
    assert absurd_reduction.status_code == 422
    unknown_region = client.patch(
        "/api/v1/admin/settings/delivery-regions/mars",
        headers=admin_headers,
        json={"feeCents": 100},
    )
    assert unknown_region.status_code == 404
    assert unknown_region.json()["code"] == "NOT_FOUND"
    duplicate_region = client.post(
        "/api/v1/admin/settings/delivery-regions",
        headers=admin_headers,
        json={
            "id": "near",
            "name": "重复片区",
            "shortName": "重复",
            "feeCents": 100,
        },
    )
    assert duplicate_region.status_code == 409
    assert duplicate_region.json()["code"] == "CONFLICT"
    bad_region_id = client.post(
        "/api/v1/admin/settings/delivery-regions",
        headers=admin_headers,
        json={"id": "Bad Id", "name": "非法 id", "shortName": "非法", "feeCents": 100},
    )
    assert bad_region_id.status_code == 422

    negative_shipping = client.patch(
        "/api/v1/admin/settings/express",
        headers=admin_headers,
        json={"shippingFeeCents": -1},
    )
    assert negative_shipping.status_code == 422
    empty_label = client.patch(
        "/api/v1/admin/settings/express",
        headers=admin_headers,
        json={"shippingLabel": "   "},
    )
    assert empty_label.status_code == 422
    long_note = client.patch(
        "/api/v1/admin/settings/express",
        headers=admin_headers,
        json={"shipNote": "字" * 256},
    )
    assert long_note.status_code == 422
    unknown_province = client.patch(
        "/api/v1/admin/settings/express",
        headers=admin_headers,
        json={"provinces": ["陕西省", "火星省"]},
    )
    assert unknown_province.status_code == 422
    assert unknown_province.json()["field"] == "provinces"
    duplicate_province = client.patch(
        "/api/v1/admin/settings/express",
        headers=admin_headers,
        json={"provinces": ["陕西省", "陕西省"]},
    )
    assert duplicate_province.status_code == 422
    assert duplicate_province.json()["field"] == "provinces"

    unknown_channel = client.patch(
        "/api/v1/admin/settings/promotions/mars",
        headers=admin_headers,
        json={"discountCents": 100},
    )
    assert unknown_channel.status_code == 422
    assert unknown_channel.json()["field"] == "channel"
    negative_threshold = client.patch(
        "/api/v1/admin/settings/promotions/local",
        headers=admin_headers,
        json={"thresholdCents": -1},
    )
    assert negative_threshold.status_code == 422
    negative_discount = client.patch(
        "/api/v1/admin/settings/promotions/express",
        headers=admin_headers,
        json={"discountCents": -1},
    )
    assert negative_discount.status_code == 422
    absurd_discount = client.patch(
        "/api/v1/admin/settings/promotions/local",
        headers=admin_headers,
        json={"discountCents": 30000},
    )
    assert absurd_discount.status_code == 422
    assert absurd_discount.json()["field"] == "discountCents"
    empty_promo_label = client.patch(
        "/api/v1/admin/settings/promotions/local",
        headers=admin_headers,
        json={"label": "   "},
    )
    assert empty_promo_label.status_code == 422
    long_promo_label = client.patch(
        "/api/v1/admin/settings/promotions/local",
        headers=admin_headers,
        json={"label": "字" * 129},
    )
    assert long_promo_label.status_code == 422

    empty_cancel = client.patch(
        "/api/v1/admin/settings/cancellation",
        headers=admin_headers,
        json={"short": "   "},
    )
    assert empty_cancel.status_code == 422
    long_cancel_short = client.patch(
        "/api/v1/admin/settings/cancellation",
        headers=admin_headers,
        json={"short": "字" * 201},
    )
    assert long_cancel_short.status_code == 422
    long_cancel_full = client.patch(
        "/api/v1/admin/settings/cancellation",
        headers=admin_headers,
        json={"full": "字" * 2001},
    )
    assert long_cancel_full.status_code == 422
    extra_cancel = client.patch(
        "/api/v1/admin/settings/cancellation",
        headers=admin_headers,
        json={"extra": "x"},
    )
    assert extra_cancel.status_code == 422

    # 所有被拒绝的请求都没有改变现有配置
    options = client.get("/api/v1/checkout/options").json()
    assert options["store"]["name"] == "素屿·暖焙 西安演示店"
    assert [r["feeCents"] for r in options["deliveryRegions"]] == [600, 1000, 1500]
    assert options["express"]["shippingFeeCents"] == 1200
    assert options["express"]["provinces"] == demo_data.EXPRESS_PROVINCES
    assert options["promotions"][0]["discountCents"] == 2000
    assert options["cancellation"]["short"] == demo_data.CANCEL_POLICY_SHORT
    with SessionLocal() as session:
        promo = session.scalar(
            select(PromotionRule).where(PromotionRule.channel == "local")
        )
        assert promo is not None
        assert promo.discount_cents == 2000


def test_region_settings_affect_new_quotes_orders_and_keep_snapshots(
    client, guest, admin_headers
):
    old_order = create_order(
        client,
        guest,
        local_delivery_draft(
            slot_id=DELIVERY_SLOT,
            sku_id="forest-6in",
            region_id="near",
            quantity=1,
            client_request_id="region-snapshot-old",
        ),
    )
    assert old_order.status_code == 201, old_order.text
    old_body = old_order.json()
    old_no = old_body["orderNo"]
    assert old_body["amounts"]["shippingFeeCents"] == 600
    assert old_body["amounts"]["shippingLabel"] == "演示片区 · 近程配送费"
    assert old_body["amounts"]["totalCents"] == 26400
    assert old_body["fulfillmentInfo"]["regionName"] == "演示片区 · 近程"

    updated = client.patch(
        "/api/v1/admin/settings/delivery-regions/near",
        headers=admin_headers,
        json={
            "name": "演示片区 · 近程更新",
            "feeCents": 700,
            "capacityReduction": 1,
        },
    )
    assert updated.status_code == 200, updated.text
    updated_body = updated.json()
    assert updated_body["id"] == "near"
    assert updated_body["name"] == "演示片区 · 近程更新"
    assert updated_body["feeCents"] == 700
    assert updated_body["capacityReduction"] == 1
    assert updated_body["isActive"] is True

    options = client.get("/api/v1/checkout/options").json()
    near_option = next(r for r in options["deliveryRegions"] if r["id"] == "near")
    assert near_option == {
        "id": "near",
        "name": "演示片区 · 近程更新",
        "shortName": "近程演示片区",
        "description": "门店周边虚构范围（演示，非真实配送范围）",
        "feeCents": 700,
        "sortOrder": 1,
    }

    quote = client.post(
        "/api/v1/checkout/quote",
        json=local_delivery_draft(
            slot_id=DELIVERY_SLOT,
            sku_id="forest-6in",
            region_id="near",
            quantity=1,
            client_request_id=None,
        ),
    ).json()
    assert quote["eligible"] is True, quote["issues"]
    assert quote["shippingFeeCents"] == 700
    assert quote["shippingLabel"] == "演示片区 · 近程更新配送费"
    assert quote["totalCents"] == 26500

    new_order = create_order(
        client,
        guest,
        local_delivery_draft(
            slot_id=DELIVERY_SLOT,
            sku_id="forest-6in",
            region_id="near",
            quantity=1,
            client_request_id="region-snapshot-new",
        ),
    )
    assert new_order.status_code == 201, new_order.text
    assert new_order.json()["amounts"]["shippingFeeCents"] == 700
    assert new_order.json()["fulfillmentInfo"]["regionName"] == "演示片区 · 近程更新"

    # 旧订单金额与片区名称快照不变
    old_after = client.get(f"/api/v1/orders/{old_no}", headers=guest["headers"]).json()
    assert old_after["amounts"]["shippingFeeCents"] == 600
    assert old_after["amounts"]["totalCents"] == 26400
    assert old_after["fulfillmentInfo"]["regionName"] == "演示片区 · 近程"

    # 新建片区 → 公共配置可见 → 可用于下单 → 停用后公共配置消失且新订单不可用
    created = client.post(
        "/api/v1/admin/settings/delivery-regions",
        headers=admin_headers,
        json={
            "id": "west",
            "name": "演示片区 · 城西",
            "shortName": "城西演示片区",
            "description": "后端验收临时片区",
            "feeCents": 800,
            "capacityReduction": 0,
            "sortOrder": 4,
            "isActive": True,
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["id"] == "west"
    regions_public = client.get("/api/v1/checkout/options").json()["deliveryRegions"]
    assert regions_public[-1]["id"] == "west"
    assert regions_public[-1]["feeCents"] == 800

    west_order = create_order(
        client,
        guest,
        local_delivery_draft(
            slot_id=DELIVERY_SLOT,
            sku_id="forest-6in",
            region_id="west",
            quantity=1,
            client_request_id="region-west-old",
        ),
    )
    assert west_order.status_code == 201, west_order.text
    west_body = west_order.json()
    west_no = west_body["orderNo"]
    assert west_body["fulfillmentInfo"]["regionId"] == "west"
    assert west_body["fulfillmentInfo"]["regionName"] == "演示片区 · 城西"
    assert west_body["fulfillmentInfo"]["addressText"] == (
        "演示市 · 演示片区 · 城西 · 演示路 18 号 2 单元 302 室"
    )
    assert west_body["amounts"]["shippingFeeCents"] == 800
    assert west_body["amounts"]["totalCents"] == 26600

    disabled = client.patch(
        "/api/v1/admin/settings/delivery-regions/west",
        headers=admin_headers,
        json={"isActive": False},
    )
    assert disabled.status_code == 200
    assert disabled.json()["isActive"] is False
    assert "west" not in [
        r["id"] for r in client.get("/api/v1/checkout/options").json()["deliveryRegions"]
    ]
    admin_regions = client.get(
        "/api/v1/admin/settings/delivery-regions", headers=admin_headers
    ).json()
    west_admin = next(r for r in admin_regions if r["id"] == "west")
    assert west_admin["isActive"] is False
    # 停用片区 id 不可修改，更新仍返回同一 id
    renamed = client.patch(
        "/api/v1/admin/settings/delivery-regions/west",
        headers=admin_headers,
        json={"description": "停用后修改说明"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["id"] == "west"
    assert renamed.json()["isActive"] is False

    quote_disabled = client.post(
        "/api/v1/checkout/quote",
        json=local_delivery_draft(
            slot_id=DELIVERY_SLOT,
            sku_id="forest-6in",
            region_id="west",
            quantity=1,
            client_request_id=None,
        ),
    ).json()
    assert quote_disabled["eligible"] is False
    assert [i["code"] for i in quote_disabled["issues"]] == ["REGION_INVALID"]
    assert quote_disabled["issues"][0]["field"] == "regionId"

    rejected_order = create_order(
        client,
        guest,
        local_delivery_draft(
            slot_id=DELIVERY_SLOT,
            sku_id="forest-6in",
            region_id="west",
            quantity=1,
            client_request_id="region-west-rejected",
        ),
    )
    assert rejected_order.status_code == 422
    assert rejected_order.json()["code"] == "REGION_INVALID"

    old_west = client.get(f"/api/v1/orders/{west_no}", headers=guest["headers"]).json()
    assert old_west["fulfillmentInfo"]["regionId"] == "west"
    assert old_west["fulfillmentInfo"]["regionName"] == "演示片区 · 城西"
    assert old_west["amounts"]["shippingFeeCents"] == 800


def test_express_settings_affect_quotes_orders_provinces_and_keep_snapshots(
    client, guest, admin_headers
):
    old_order = create_order(
        client,
        guest,
        express_draft(
            slot_id=EXPRESS_SLOT,
            quantity=1,
            customizations={},
            client_request_id="express-settings-old",
        ),
    )
    assert old_order.status_code == 201, old_order.text
    old_body = old_order.json()
    old_no = old_body["orderNo"]
    assert old_body["amounts"]["shippingFeeCents"] == 1200
    assert old_body["amounts"]["shippingLabel"] == "全国快递模拟运费"
    assert old_body["amounts"]["totalCents"] == 7000
    assert "预计发货日" in old_body["fulfillmentInfo"]["shipNote"]

    updated = client.patch(
        "/api/v1/admin/settings/express",
        headers=admin_headers,
        json={
            "shippingFeeCents": 1500,
            "shippingLabel": "全国快递新运费",
            "feeNote": "新运费说明",
            "shipNote": "新寄送提示（后端验收）",
            "provinces": ["陕西省", "北京市"],
        },
    )
    assert updated.status_code == 200, updated.text
    updated_body = updated.json()
    assert updated_body["shippingFeeCents"] == 1500
    assert updated_body["shippingLabel"] == "全国快递新运费"
    assert updated_body["feeNote"] == "新运费说明"
    assert updated_body["shipNote"] == "新寄送提示（后端验收）"
    assert updated_body["provinces"] == ["陕西省", "北京市"]
    assert len(updated_body["availableProvinces"]) == 31

    public_express = client.get("/api/v1/checkout/options").json()["express"]
    assert public_express == {
        "shippingFeeCents": 1500,
        "shippingLabel": "全国快递新运费",
        "shipNote": "新寄送提示（后端验收）",
        "provinces": ["陕西省", "北京市"],
    }

    quote = client.post(
        "/api/v1/checkout/quote",
        json=express_draft(
            slot_id=EXPRESS_SLOT,
            quantity=1,
            customizations={},
            client_request_id=None,
        ),
    ).json()
    assert quote["eligible"] is True, quote["issues"]
    assert quote["shippingFeeCents"] == 1500
    assert quote["shippingLabel"] == "全国快递新运费"
    assert quote["totalCents"] == 7300

    new_order = create_order(
        client,
        guest,
        express_draft(
            slot_id=EXPRESS_SLOT,
            quantity=1,
            customizations={},
            client_request_id="express-settings-new",
        ),
    )
    assert new_order.status_code == 201, new_order.text
    new_body = new_order.json()
    assert new_body["amounts"]["shippingFeeCents"] == 1500
    assert new_body["amounts"]["shippingLabel"] == "全国快递新运费"
    assert new_body["amounts"]["totalCents"] == 7300
    assert new_body["fulfillmentInfo"]["shipNote"] == "新寄送提示（后端验收）"

    # 旧订单金额与寄送提示快照不变
    old_after = client.get(f"/api/v1/orders/{old_no}", headers=guest["headers"]).json()
    assert old_after["amounts"]["shippingFeeCents"] == 1200
    assert old_after["amounts"]["shippingLabel"] == "全国快递模拟运费"
    assert old_after["amounts"]["totalCents"] == 7000
    assert old_after["fulfillmentInfo"]["shipNote"] == old_body["fulfillmentInfo"]["shipNote"]

    # 被停用的省份不能用于新订单
    disabled_province = express_draft(
        slot_id=EXPRESS_SLOT,
        quantity=1,
        customizations={},
        address={
            "province": "广东省",
            "city": "广州市",
            "district": "天河区",
            "detail": "演示路 1 号 3 单元 502 室",
        },
        client_request_id="express-settings-disabled-province",
    )
    rejected = create_order(client, guest, disabled_province)
    assert rejected.status_code == 422
    assert rejected.json()["code"] == "VALIDATION_ERROR"
    assert rejected.json()["field"] == "province"


def test_promotion_cancellation_and_store_updates_keep_old_order_snapshots(
    client, guest, admin_headers
):
    old_order = create_order(
        client,
        guest,
        pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=2,
            customizations={"candles": "classic"},
            client_request_id="settings-old-order",
        ),
    )
    assert old_order.status_code == 201, old_order.text
    old_body = old_order.json()
    old_no = old_body["orderNo"]
    assert old_body["amounts"]["discountCents"] == 2000
    assert old_body["amounts"]["discountLabel"] == "西安鲜作满 ¥268 减 ¥20"
    assert old_body["amounts"]["totalCents"] == 45600
    assert old_body["cancelPolicy"] == demo_data.CANCEL_POLICY_FULL
    assert old_body["fulfillmentInfo"]["storeName"] == "素屿·暖焙 西安演示店"
    assert old_body["fulfillmentInfo"]["storeAddress"] == (
        "西安市 · 演示街区 1 号（虚构地址，非真实门店）"
    )

    promo = client.patch(
        "/api/v1/admin/settings/promotions/local",
        headers=admin_headers,
        json={
            "label": "西安鲜作满 ¥200 减 ¥15",
            "thresholdCents": 20000,
            "discountCents": 1500,
        },
    )
    assert promo.status_code == 200, promo.text
    assert promo.json() == {
        "channel": "local",
        "label": "西安鲜作满 ¥200 减 ¥15",
        "thresholdCents": 20000,
        "discountCents": 1500,
        "isActive": True,
    }
    public_promos = client.get("/api/v1/checkout/options").json()["promotions"]
    assert public_promos[0] == {
        "channel": "local",
        "label": "西安鲜作满 ¥200 减 ¥15",
        "thresholdCents": 20000,
        "discountCents": 1500,
    }

    quote_new_promo = client.post(
        "/api/v1/checkout/quote",
        json=pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=2,
            customizations={"candles": "classic"},
            client_request_id=None,
        ),
    ).json()
    assert quote_new_promo["eligible"] is True, quote_new_promo["issues"]
    assert quote_new_promo["discountCents"] == 1500
    assert quote_new_promo["discountLabel"] == "西安鲜作满 ¥200 减 ¥15"
    assert quote_new_promo["promotionProgress"]["thresholdCents"] == 20000
    assert quote_new_promo["totalCents"] == 46100

    promo_order = create_order(
        client,
        guest,
        pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=2,
            customizations={"candles": "classic"},
            client_request_id="settings-promo-new",
        ),
    )
    assert promo_order.status_code == 201, promo_order.text
    assert promo_order.json()["amounts"]["discountCents"] == 1500
    assert promo_order.json()["amounts"]["totalCents"] == 46100

    # 停用满减：公共配置不再返回，新 Quote 不再优惠
    disabled_promo = client.patch(
        "/api/v1/admin/settings/promotions/local",
        headers=admin_headers,
        json={"isActive": False},
    )
    assert disabled_promo.status_code == 200
    assert disabled_promo.json()["isActive"] is False
    public_promos = client.get("/api/v1/checkout/options").json()["promotions"]
    assert [p["channel"] for p in public_promos] == ["express"]
    quote_no_promo = client.post(
        "/api/v1/checkout/quote",
        json=pickup_draft(
            slot_id=PICKUP_SLOT,
            quantity=1,
            customizations={"candles": "classic"},
            client_request_id=None,
        ),
    ).json()
    assert quote_no_promo["discountCents"] == 0
    assert quote_no_promo["discountLabel"] is None
    assert quote_no_promo["promotionProgress"] == {
        "label": "",
        "thresholdCents": 0,
        "discountCents": 0,
        "remainingCents": 0,
        "unlocked": False,
    }

    # 取消说明：新订单保存新说明，旧订单保持原说明；公共配置同步
    cancel_update = client.patch(
        "/api/v1/admin/settings/cancellation",
        headers=admin_headers,
        json={"short": "新的短说明", "full": "新的完整取消与退款说明（后端验收）"},
    )
    assert cancel_update.status_code == 200, cancel_update.text
    assert cancel_update.json() == {
        "short": "新的短说明",
        "full": "新的完整取消与退款说明（后端验收）",
    }
    assert client.get("/api/v1/checkout/options").json()["cancellation"] == {
        "short": "新的短说明",
        "full": "新的完整取消与退款说明（后端验收）",
    }
    new_cancel_order = create_order(
        client,
        guest,
        pickup_draft(
            slot_id=PICKUP_SLOT_ALT,
            quantity=1,
            client_request_id="settings-cancel-new",
        ),
    )
    assert new_cancel_order.status_code == 201, new_cancel_order.text
    assert new_cancel_order.json()["cancelPolicy"] == "新的完整取消与退款说明（后端验收）"

    # 门店修改：id 不变；新订单使用新门店快照，旧订单保持旧快照
    store_update = client.patch(
        "/api/v1/admin/settings/store",
        headers=admin_headers,
        json={
            "name": "素屿·暖焙 西安演示店（验收更新）",
            "address": "西安市 · 演示街区 2 号（虚构更新）",
            "hours": "09:30–20:00（演示）",
            "phone": "029-1111 2222（演示）",
            "closedNote": "周二店休（演示）",
        },
    )
    assert store_update.status_code == 200, store_update.text
    store_body = store_update.json()
    assert store_body["id"] == "xian-demo-store"
    assert store_body["name"] == "素屿·暖焙 西安演示店（验收更新）"
    assert store_body["closedNote"] == "周二店休（演示）"
    public_store = client.get("/api/v1/checkout/options").json()["store"]
    assert public_store == {
        "id": "xian-demo-store",
        "name": "素屿·暖焙 西安演示店（验收更新）",
        "address": "西安市 · 演示街区 2 号（虚构更新）",
        "hours": "09:30–20:00（演示）",
        "phone": "029-1111 2222（演示）",
        "closedNote": "周二店休（演示）",
    }
    new_store_order = create_order(
        client,
        guest,
        pickup_draft(
            slot_id=PICKUP_SLOT_ALT,
            quantity=1,
            client_request_id="settings-store-new",
        ),
    )
    assert new_store_order.status_code == 201, new_store_order.text
    new_store_info = new_store_order.json()["fulfillmentInfo"]
    assert new_store_info["storeName"] == "素屿·暖焙 西安演示店（验收更新）"
    assert new_store_info["storeAddress"] == "西安市 · 演示街区 2 号（虚构更新）"

    # 旧订单全部快照保持不变
    old_after = client.get(f"/api/v1/orders/{old_no}", headers=guest["headers"]).json()
    assert old_after["amounts"]["discountCents"] == 2000
    assert old_after["amounts"]["discountLabel"] == "西安鲜作满 ¥268 减 ¥20"
    assert old_after["amounts"]["totalCents"] == 45600
    assert old_after["cancelPolicy"] == demo_data.CANCEL_POLICY_FULL
    assert old_after["fulfillmentInfo"]["storeName"] == "素屿·暖焙 西安演示店"
    assert old_after["fulfillmentInfo"]["storeAddress"] == (
        "西安市 · 演示街区 1 号（虚构地址，非真实门店）"
    )
    promo_old = client.get(
        f"/api/v1/orders/{promo_order.json()['orderNo']}", headers=guest["headers"]
    ).json()
    assert promo_old["amounts"]["discountCents"] == 1500
    assert promo_old["cancelPolicy"] == demo_data.CANCEL_POLICY_FULL
