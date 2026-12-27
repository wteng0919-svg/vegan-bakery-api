from __future__ import annotations

import re

from app.core.db import SessionLocal
from app.modules.catalog.models import Product, ProductSku
from sqlalchemy import func, select

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _product_payload(**overrides):
    payload = {
        "name": "季节限定烘焙",
        "categoryId": "seasonal",
        "tagline": "当季限定",
        "description": "用于后端验收的新商品描述",
        "story": "新品故事",
        "ingredients": ["低筋小麦粉", "燕麦奶"],
        "allergens": ["小麦（麸质）"],
        "storage": "常温密封",
        "shelfLife": "3 日",
        "leadTimeDays": 1,
        "badge": "新品",
        "highlights": ["亮点一", "亮点二"],
        "channels": ["local"],
        "sortOrder": 9,
    }
    payload.update(overrides)
    return payload


def _sku_payload(**overrides):
    payload = {
        "specLabel": "6 英寸 · 约 4–6 人分享",
        "code": "SY-SEASON-6",
        "priceCents": 8800,
        "maxPerOrder": 2,
        "fulfillments": ["pickup", "local_delivery"],
        "isActive": True,
        "trackInventory": False,
    }
    payload.update(overrides)
    return payload


def _seed_customizations(sku_id: str):
    return [
        {
            "id": "message",
            "type": "text",
            "label": "祝福语",
            "group": "gift",
            "helpText": "最多 10 个字",
            "required": False,
            "maxLength": 10,
            "placeholder": "写一句祝福",
            "defaultValue": "",
        },
        {
            "id": "sauce",
            "type": "choice",
            "label": "酱料",
            "group": "cake",
            "required": True,
            "defaultValue": "none",
            "choices": [
                {"value": "none", "label": "不加", "priceDeltaCents": 0},
                {"value": "extra", "label": "加浓", "priceDeltaCents": 500, "hint": "+¥5"},
            ],
        },
    ]


def test_product_lifecycle_draft_sku_customizations_and_public_visibility(
    client, admin_headers
):
    # 新建分类：后台立即可见，公共分类返回 value/label/description
    created_category = client.post(
        "/api/v1/admin/categories",
        headers=admin_headers,
        json={
            "id": "seasonal",
            "name": "季节限定",
            "description": "季节限定分类描述",
            "sortOrder": 4,
            "isActive": True,
        },
    )
    assert created_category.status_code == 201, created_category.text
    category = created_category.json()
    assert category == {
        "id": "seasonal",
        "name": "季节限定",
        "description": "季节限定分类描述",
        "sortOrder": 4,
        "isActive": True,
        "productCount": 0,
    }
    public_categories = client.get("/api/v1/categories").json()
    assert [c["value"] for c in public_categories] == ["cake", "dessert", "bakery", "seasonal"]

    # 新建商品默认下架草稿；未填写 slug 时生成安全且唯一的标识
    created = client.post(
        "/api/v1/admin/products", headers=admin_headers, json=_product_payload()
    )
    assert created.status_code == 201, created.text
    product = created.json()
    product_id = product["id"]
    slug = product["slug"]
    assert product_id.startswith("p-")
    assert SLUG_RE.match(slug)
    assert product["isActive"] is False
    assert product["imageKey"] == ""
    assert product["images"] == []
    assert product["category"] == "seasonal"
    assert product["categoryName"] == "季节限定"
    assert product["categoryIsActive"] is True
    assert product["sortOrder"] == 9
    assert product["skus"] == []

    # 草稿顾客端不可见
    public_local = client.get("/api/v1/products", params={"channel": "local"}).json()
    assert slug not in [item["slug"] for item in public_local]
    assert client.get(f"/api/v1/products/{slug}").status_code == 404

    # 没有启用 SKU 时不能上架
    cannot_activate = client.patch(
        f"/api/v1/admin/products/{product_id}",
        headers=admin_headers,
        json={"isActive": True},
    )
    assert cannot_activate.status_code == 422
    assert cannot_activate.json()["code"] == "VALIDATION_ERROR"
    assert cannot_activate.json()["field"] == "isActive"

    # 添加 SKU；与销售通道不兼容的履约方式被拒绝且不留下数据
    bad_sku = client.post(
        f"/api/v1/admin/products/{product_id}/skus",
        headers=admin_headers,
        json=_sku_payload(code="SY-BAD-COMBO", fulfillments=["express"]),
    )
    assert bad_sku.status_code == 422
    assert bad_sku.json()["field"] == "fulfillments"
    admin_product = next(
        p
        for p in client.get("/api/v1/admin/products", headers=admin_headers).json()
        if p["id"] == product_id
    )
    assert admin_product["skus"] == []

    sku_created = client.post(
        f"/api/v1/admin/products/{product_id}/skus",
        headers=admin_headers,
        json=_sku_payload(),
    )
    assert sku_created.status_code == 201, sku_created.text
    sku = sku_created.json()["skus"][0]
    sku_id = sku["id"]
    assert sku_id.startswith("sku-")
    assert sku["code"] == "SY-SEASON-6"
    assert sku["priceCents"] == 8800
    assert sku["isActive"] is True
    assert sku["trackInventory"] is False
    assert sku["sortOrder"] == 1
    assert sku["imageKey"] == ""

    # 整组保存定制项
    put = client.put(
        f"/api/v1/admin/skus/{sku_id}/customizations",
        headers=admin_headers,
        json=_seed_customizations(sku_id),
    )
    assert put.status_code == 200, put.text
    saved = put.json()
    assert [opt["id"] for opt in saved] == ["message", "sauce"]
    assert saved[0]["maxLength"] == 10
    assert "choices" not in saved[0]
    assert [c["value"] for c in saved[1]["choices"]] == ["none", "extra"]
    fetched = client.get(
        f"/api/v1/admin/skus/{sku_id}/customizations", headers=admin_headers
    )
    assert fetched.status_code == 200
    assert fetched.json() == saved

    # 上架商品：公共列表与详情可见；公共接口不暴露库存管理细节
    activated = client.patch(
        f"/api/v1/admin/products/{product_id}",
        headers=admin_headers,
        json={"isActive": True},
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["isActive"] is True
    seasonal_public = client.get(
        "/api/v1/products", params={"channel": "local", "category": "seasonal"}
    ).json()
    assert [item["slug"] for item in seasonal_public] == [slug]
    detail = client.get(f"/api/v1/products/{slug}").json()
    assert detail["category"] == "seasonal"
    assert detail["categoryName"] == "季节限定"
    assert detail["imageKey"] == ""
    assert detail.get("imageUrl") is None
    assert detail["images"] == []
    assert [opt["id"] for opt in detail["skus"][0]["customizations"]] == ["message", "sauce"]
    assert "trackInventory" not in detail["skus"][0]
    assert "sortOrder" not in detail["skus"][0]
    assert "isActive" not in detail["skus"][0]

    # PATCH 只更新传入字段，且修改名称不影响 slug
    updated = client.patch(
        f"/api/v1/admin/products/{product_id}",
        headers=admin_headers,
        json={
            "name": "季节限定烘焙·改名",
            "categoryId": "dessert",
            "tagline": "新副标题",
            "description": "新的完整描述",
            "story": "新的故事",
            "ingredients": ["燕麦", "可可"],
            "allergens": ["燕麦"],
            "storage": "0–4℃ 冷藏",
            "shelfLife": "2 日",
            "leadTimeDays": 2,
            "badge": "招牌",
            "highlights": ["新亮点"],
            "sortOrder": 3,
            "channels": ["local"],
        },
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["slug"] == slug
    assert body["name"] == "季节限定烘焙·改名"
    assert body["category"] == "dessert"
    assert body["categoryName"] == "轻盈甜点"
    assert body["ingredients"] == ["燕麦", "可可"]
    assert body["allergens"] == ["燕麦"]
    assert body["highlights"] == ["新亮点"]
    assert body["storage"] == "0–4℃ 冷藏"
    assert body["shelfLife"] == "2 日"
    assert body["leadTimeDays"] == 2
    assert body["badge"] == "招牌"
    assert body["sortOrder"] == 3
    assert body["skus"][0]["priceCents"] == 8800
    assert body["skus"][0]["customizations"][0]["label"] == "祝福语"

    # 分类停用后公共列表/详情/分类接口隐藏，后台仍可见且商品数保留
    disable_category = client.patch(
        "/api/v1/admin/categories/dessert",
        headers=admin_headers,
        json={"isActive": False},
    )
    assert disable_category.status_code == 200
    assert disable_category.json()["isActive"] is False
    assert disable_category.json()["productCount"] >= 1
    assert "dessert" not in [c["value"] for c in client.get("/api/v1/categories").json()]
    assert slug not in [
        item["slug"]
        for item in client.get("/api/v1/products", params={"channel": "local"}).json()
    ]
    assert client.get(f"/api/v1/products/{slug}").status_code == 404
    admin_categories = client.get("/api/v1/admin/categories", headers=admin_headers).json()
    dessert_admin = next(c for c in admin_categories if c["id"] == "dessert")
    assert dessert_admin["isActive"] is False
    reenable_category = client.patch(
        "/api/v1/admin/categories/dessert",
        headers=admin_headers,
        json={"isActive": True},
    )
    assert reenable_category.status_code == 200
    assert client.get(f"/api/v1/products/{slug}").status_code == 200

    # 商品下架后公共列表与详情不可售，后台仍可见
    offline = client.patch(
        f"/api/v1/admin/products/{product_id}",
        headers=admin_headers,
        json={"isActive": False},
    )
    assert offline.status_code == 200
    assert offline.json()["isActive"] is False
    assert slug not in [
        item["slug"]
        for item in client.get("/api/v1/products", params={"channel": "local"}).json()
    ]
    assert client.get(f"/api/v1/products/{slug}").status_code == 404
    admin_product = next(
        p
        for p in client.get("/api/v1/admin/products", headers=admin_headers).json()
        if p["id"] == product_id
    )
    assert admin_product["isActive"] is False
    assert admin_product["skus"][0]["isActive"] is True


def test_catalog_admin_validation_conflicts_and_transactional_rollback(client, admin_headers):
    # 非法 slug（大写/空格）被 422 拒绝
    bad_slug = client.post(
        "/api/v1/admin/products",
        headers=admin_headers,
        json=_product_payload(slug="Bad Slug!", categoryId="cake"),
    )
    assert bad_slug.status_code == 422
    assert bad_slug.json()["code"] == "VALIDATION_ERROR"
    assert bad_slug.json()["field"] == "slug"

    # 分类重复 id 冲突、名称为空/未知分类被拒绝
    duplicate_category = client.post(
        "/api/v1/admin/categories",
        headers=admin_headers,
        json={"id": "cake", "name": "重复分类"},
    )
    assert duplicate_category.status_code == 409
    assert duplicate_category.json()["code"] == "CONFLICT"
    assert duplicate_category.json()["field"] == "id"
    empty_category = client.post(
        "/api/v1/admin/categories",
        headers=admin_headers,
        json={"id": "empty-name", "name": "   "},
    )
    assert empty_category.status_code == 422
    missing_category = client.patch(
        "/api/v1/admin/categories/no-such-category",
        headers=admin_headers,
        json={"name": "x"},
    )
    assert missing_category.status_code == 404

    unknown_category = client.post(
        "/api/v1/admin/products",
        headers=admin_headers,
        json=_product_payload(slug="unknown-cat", categoryId="no-such"),
    )
    assert unknown_category.status_code == 422
    assert unknown_category.json()["field"] == "categoryId"

    # 初始 SKU 重复编码：整个创建事务回滚，不留下商品或 SKU
    duplicate_skus = client.post(
        "/api/v1/admin/products",
        headers=admin_headers,
        json=_product_payload(
            slug="rollback-duplicate-skus",
            categoryId="cake",
            skus=[
                _sku_payload(code="SY-DUP-CODE"),
                _sku_payload(code="SY-DUP-CODE", specLabel="另一规格"),
            ],
        ),
    )
    assert duplicate_skus.status_code == 409
    assert duplicate_skus.json()["code"] == "CONFLICT"
    assert duplicate_skus.json()["field"] == "code"
    admin_slugs = [
        p["slug"] for p in client.get("/api/v1/admin/products", headers=admin_headers).json()
    ]
    assert "rollback-duplicate-skus" not in admin_slugs
    with SessionLocal() as session:
        assert session.scalar(select(func.count(ProductSku.id)).where(ProductSku.code == "SY-DUP-CODE")) == 0

    # 负价格 / 错误通道履约组合：422 且事务回滚
    negative_price = client.post(
        "/api/v1/admin/products",
        headers=admin_headers,
        json=_product_payload(
            slug="negative-price",
            categoryId="cake",
            skus=[_sku_payload(code="SY-NEG-1", priceCents=-1)],
        ),
    )
    assert negative_price.status_code == 422
    assert negative_price.json()["code"] == "VALIDATION_ERROR"
    bad_combo = client.post(
        "/api/v1/admin/products",
        headers=admin_headers,
        json=_product_payload(
            slug="bad-combo",
            categoryId="cake",
            skus=[_sku_payload(code="SY-BAD-1", fulfillments=["express"])],
        ),
    )
    assert bad_combo.status_code == 422
    assert bad_combo.json()["field"] == "fulfillments"
    admin_slugs = [
        p["slug"] for p in client.get("/api/v1/admin/products", headers=admin_headers).json()
    ]
    assert "negative-price" not in admin_slugs
    assert "bad-combo" not in admin_slugs

    # 重复 slug 冲突
    first = client.post(
        "/api/v1/admin/products",
        headers=admin_headers,
        json=_product_payload(slug="same-slug", categoryId="cake"),
    )
    assert first.status_code == 201
    duplicate_slug = client.post(
        "/api/v1/admin/products",
        headers=admin_headers,
        json=_product_payload(slug="same-slug", categoryId="cake", name="重复 slug"),
    )
    assert duplicate_slug.status_code == 409
    assert duplicate_slug.json()["field"] == "slug"

    # 新商品 + 库存 SKU：trackInventory 为真时同一事务创建库存；上架后可售
    express_created = client.post(
        "/api/v1/admin/products",
        headers=admin_headers,
        json=_product_payload(
            slug="express-new-loaf",
            categoryId="bakery",
            name="常温新品",
            channels=["express"],
            skus=[
                _sku_payload(
                    code="SY-EXP-1",
                    fulfillments=["express"],
                    trackInventory=True,
                    initialStock=7,
                )
            ],
        ),
    )
    assert express_created.status_code == 201, express_created.text
    express_product = express_created.json()
    express_id = express_product["id"]
    express_sku = express_product["skus"][0]
    express_sku_id = express_sku["id"]
    assert express_sku["trackInventory"] is True
    inventory = client.get(
        f"/api/v1/admin/inventory/{express_sku_id}", headers=admin_headers
    )
    assert inventory.status_code == 200
    assert inventory.json() == {
        "skuId": express_sku_id,
        "stockQuantity": 7,
        "reservedQuantity": 0,
        "soldQuantity": 0,
    }
    invalid_stock = client.post(
        f"/api/v1/admin/products/{express_id}/skus",
        headers=admin_headers,
        json=_sku_payload(
            code="SY-EXP-BAD-STOCK",
            fulfillments=["express"],
            trackInventory=False,
            initialStock=3,
        ),
    )
    assert invalid_stock.status_code == 422
    assert invalid_stock.json()["field"] == "initialStock"
    duplicate_code = client.post(
        f"/api/v1/admin/products/{express_id}/skus",
        headers=admin_headers,
        json=_sku_payload(
            code="SY-EXP-1",
            fulfillments=["express"],
            trackInventory=True,
            initialStock=1,
        ),
    )
    assert duplicate_code.status_code == 409
    assert duplicate_code.json()["field"] == "code"
    negative_sku = client.post(
        f"/api/v1/admin/products/{express_id}/skus",
        headers=admin_headers,
        json=_sku_payload(code="SY-EXP-NEG", fulfillments=["express"], priceCents=-5),
    )
    assert negative_sku.status_code == 422
    second_sku = client.post(
        f"/api/v1/admin/products/{express_id}/skus",
        headers=admin_headers,
        json=_sku_payload(
            code="SY-EXP-2",
            fulfillments=["express"],
            specLabel="礼盒装",
            trackInventory=True,
            initialStock=2,
        ),
    )
    assert second_sku.status_code == 201, second_sku.text
    second_sku_id = next(s for s in second_sku.json()["skus"] if s["code"] == "SY-EXP-2")["id"]

    # SKU 编码更新冲突、履约方式与通道不兼容、商品通道变更导致现有 SKU 不兼容均被拒绝
    conflict_update = client.patch(
        f"/api/v1/admin/skus/{second_sku_id}",
        headers=admin_headers,
        json={"code": "SY-EXP-1"},
    )
    assert conflict_update.status_code == 409
    assert conflict_update.json()["field"] == "code"
    bad_fulfillment_update = client.patch(
        f"/api/v1/admin/skus/{second_sku_id}",
        headers=admin_headers,
        json={"fulfillments": ["pickup"]},
    )
    assert bad_fulfillment_update.status_code == 422
    assert bad_fulfillment_update.json()["field"] == "fulfillments"
    bad_channel_update = client.patch(
        f"/api/v1/admin/products/{express_id}",
        headers=admin_headers,
        json={"channels": ["local"]},
    )
    assert bad_channel_update.status_code == 422
    assert bad_channel_update.json()["field"] == "channels"
    reloaded = next(
        p
        for p in client.get("/api/v1/admin/products", headers=admin_headers).json()
        if p["id"] == express_id
    )
    assert reloaded["channels"] == ["express"]
    assert {s["code"] for s in reloaded["skus"]} == {"SY-EXP-1", "SY-EXP-2"}
    assert next(s for s in reloaded["skus"] if s["id"] == second_sku_id)["fulfillments"] == ["express"]

    # 上架新商品后公共接口可见，且不暴露 trackInventory
    activate = client.patch(
        f"/api/v1/admin/products/{express_id}",
        headers=admin_headers,
        json={"isActive": True},
    )
    assert activate.status_code == 200, activate.text
    public_express = client.get(
        "/api/v1/products", params={"channel": "express", "category": "bakery"}
    ).json()
    public_new = next(p for p in public_express if p["slug"] == "express-new-loaf")
    assert public_new["skus"][0]["code"] in {"SY-EXP-1", "SY-EXP-2"}
    assert all("trackInventory" not in sku for sku in public_new["skus"])

    # 非法定制项：整组校验失败且不改变已保存定义
    sku_id = express_sku_id
    baseline = [
        {
            "id": "note",
            "type": "text",
            "label": "备注",
            "group": "note",
            "maxLength": 20,
            "defaultValue": "",
        },
        {
            "id": "pack",
            "type": "choice",
            "label": "包装",
            "group": "gift",
            "defaultValue": "plain",
            "choices": [
                {"value": "plain", "label": "简装", "priceDeltaCents": 0},
                {"value": "gift", "label": "礼盒", "priceDeltaCents": 300},
            ],
        },
    ]
    ok = client.put(
        f"/api/v1/admin/skus/{sku_id}/customizations",
        headers=admin_headers,
        json=baseline,
    )
    assert ok.status_code == 200, ok.text

    def _put_customizations(payload):
        return client.put(
            f"/api/v1/admin/skus/{sku_id}/customizations",
            headers=admin_headers,
            json=payload,
        )

    invalid_payloads = [
        [baseline[0], {**baseline[0], "label": "重复 id"}],
        [
            baseline[0],
            {
                **baseline[1],
                "choices": [
                    {"value": "dup", "label": "A", "priceDeltaCents": 0},
                    {"value": "dup", "label": "B", "priceDeltaCents": 100},
                ],
                "defaultValue": "dup",
            },
        ],
        [{**baseline[1], "defaultValue": "missing"}],
        [{**baseline[0], "defaultValue": "字" * 21}],
        [{**baseline[0], "group": "evil"}],
        [{**baseline[0], "id": "UPPER_ID"}],
        [{**baseline[0], "id": "x" * 80}],
        [
            {
                **baseline[1],
                "choices": [
                    {"value": "a" * 65, "label": "太长", "priceDeltaCents": 0}
                ],
                "defaultValue": "a" * 65,
            }
        ],
        [{**baseline[0], "unexpected": {"nested": "object"}}],
        [{**baseline[0], "choices": [{"value": "a", "label": "A", "priceDeltaCents": 0}]}],
        [{**baseline[0], "maxLength": 0}],
        [
            {
                **baseline[1],
                "choices": [
                    {"value": "neg", "label": "负价差", "priceDeltaCents": -100}
                ],
                "defaultValue": "neg",
            }
        ],
        [{**baseline[0], "id": f"note{i}", "label": f"选项{i}"} for i in range(21)],
    ]
    for payload in invalid_payloads:
        rejected = _put_customizations(payload)
        assert rejected.status_code == 422, (payload, rejected.text)
        assert rejected.json()["code"] == "VALIDATION_ERROR"
    unchanged = client.get(
        f"/api/v1/admin/skus/{sku_id}/customizations", headers=admin_headers
    )
    assert unchanged.status_code == 200
    assert unchanged.json() == ok.json()
    missing_sku = _put_customizations_for(client, admin_headers, "ghost-sku", baseline)
    assert missing_sku.status_code == 404
    assert missing_sku.json()["code"] == "NOT_FOUND"

    # 自定义项整组更新保留同一 option id，移除的模板项被停用而不影响后续保存
    updated_options = [
        {
            "id": "pack",
            "type": "choice",
            "label": "新包装",
            "group": "gift",
            "defaultValue": "gift",
            "choices": [
                {"value": "gift", "label": "礼盒", "priceDeltaCents": 500},
                {"value": "eco", "label": "环保袋", "priceDeltaCents": 0},
            ],
        }
    ]
    replaced = _put_customizations(updated_options)
    assert replaced.status_code == 200, replaced.text
    assert [opt["id"] for opt in replaced.json()] == ["pack"]
    assert replaced.json()[0]["label"] == "新包装"
    assert replaced.json()[0]["defaultValue"] == "gift"
    assert [c["value"] for c in replaced.json()[0]["choices"]] == ["gift", "eco"]
    reloaded_product = next(
        p
        for p in client.get("/api/v1/admin/products", headers=admin_headers).json()
        if p["id"] == express_id
    )
    assert [opt["id"] for opt in reloaded_product["skus"][0]["customizations"]] == [
        opt["id"] for opt in replaced.json()
    ]


def _put_customizations_for(client, admin_headers, sku_id: str, payload):
    return client.put(
        f"/api/v1/admin/skus/{sku_id}/customizations",
        headers=admin_headers,
        json=payload,
    )
