from __future__ import annotations

from datetime import timedelta

import pytest

from app.core.errors import AppError
from app.modules.checkout import domain
from app.modules.checkout import form_rules
from app.modules.orders.models import Order
from app.modules.orders.state_machine import validate_admin_transition


def _spec(**overrides) -> domain.SkuSpec:
    options = (
        domain.OptionSpec(
            key="plaque",
            type="text",
            label="生日牌文字",
            group="cake",
            required=overrides.get("plaque_required", False),
            max_length=12,
        ),
        domain.OptionSpec(
            key="candles",
            type="choice",
            label="蜡烛搭配",
            group="cake",
            default_value="classic",
            required=overrides.get("candles_required", False),
            choices=(
                domain.ChoiceSpec("classic", "原色细蜡烛 · 6 支", 0),
                domain.ChoiceSpec("star", "星星蜡烛 · 6 支", 300, "价差 +¥3"),
                domain.ChoiceSpec("none", "不需要蜡烛", 0),
            ),
        ),
        domain.OptionSpec(
            key="note",
            type="text",
            label="订单备注",
            group="note",
            max_length=60,
        ),
    )
    return domain.SkuSpec(
        sku_id="berry-6in",
        product_id="p-berry",
        product_slug="berry-good-times",
        product_name="莓好时光",
        product_category="cake",
        sku_code="SY-BERRY-6",
        spec_label="6 英寸 · 约 4–6 人分享",
        price_cents=23800,
        image_key="berry",
        fulfillments=frozenset({"pickup", "local_delivery"}),
        max_per_order=2,
        track_inventory=False,
        is_active=True,
        product_is_active=True,
        product_channels=frozenset({"local"}),
        lead_time_days=2,
        options=options,
    )


def test_customization_validation_length_required_and_choice():
    sku = _spec(plaque_required=True)
    issues = domain.validate_customizations(
        sku, {"plaque": "  ", "candles": "fireworks"}
    )
    assert ("plaque", "请填写生日牌文字") in issues
    assert ("candles", "蜡烛搭配的选项无效，请重新选择") in issues

    too_long = domain.validate_customizations(
        sku, {"plaque": "一二三四五六七八九十十一十二十三", "candles": "star"}
    )
    assert too_long == [("plaque", "生日牌文字最多 12 个字")]

    too_long_note = domain.validate_customizations(sku, {"plaque": "小满", "note": "字" * 61})
    assert ("note", "订单备注最多 60 个字") in too_long_note

    assert domain.validate_customizations(sku, {"plaque": "小满", "candles": "star"}) == []


def test_selection_price_delta_normalization_and_summary():
    sku = _spec()
    selection = domain.calculate_selection(
        sku, {"plaque": "  小满 生日快乐  ", "candles": "star", "card": "", "unknown": "x"}
    )
    assert selection.delta_cents == 300
    assert selection.unit_price_cents == 24100
    assert selection.customizations["plaque"] == "小满 生日快乐"
    assert "unknown" not in selection.customizations
    assert selection.custom_summary == (
        "生日牌文字：小满 生日快乐",
        "蜡烛搭配：星星蜡烛 · 6 支（+¥3）",
    )

    fallback = domain.calculate_selection(sku, {"candles": "not-a-choice"})
    assert fallback.customizations["candles"] == "classic"
    assert fallback.delta_cents == 0
    assert fallback.unit_price_cents == 23800


def test_calculate_selection_ignores_empty_text_lines():
    sku = _spec()
    selection = domain.calculate_selection(sku, {})
    # 选项默认值（蜡烛 classic）会生成一行，空文本项不会生成
    assert [line.option_id for line in selection.lines] == ["candles"]
    assert selection.lines[0].value == "classic"
    assert selection.lines[0].price_delta_cents == 0
    assert selection.custom_summary == ("蜡烛搭配：原色细蜡烛 · 6 支",)
    assert selection.delta_cents == 0


def test_evaluate_items_quantity_limit_clamps_and_cumulative_check():
    sku = _spec()
    result = domain.evaluate_items(
        [domain.CartItemData("berry-6in", 5, {"candles": "star"})],
        {"berry-6in": sku},
        channel="local",
        fulfillment="pickup",
        channel_fulfillments={"local": {"pickup", "local_delivery"}, "express": {"express"}},
    )
    assert len(result.lines) == 1
    assert result.lines[0].quantity == 2  # 超出限购时按上限截断并给出 issue
    assert [issue.code for issue in result.issues] == ["QUANTITY_LIMIT"]
    assert result.total_quantity == 2

    cumulative = domain.evaluate_items(
        [
            domain.CartItemData("berry-6in", 2, {"plaque": "A"}),
            domain.CartItemData("berry-6in", 1, {"plaque": "B"}),
        ],
        {"berry-6in": sku},
        channel="local",
        fulfillment="pickup",
        channel_fulfillments={"local": {"pickup"}},
    )
    assert any(issue.code == "QUANTITY_LIMIT" for issue in cumulative.issues)
    assert cumulative.total_quantity == 3

    zero = domain.evaluate_items(
        [domain.CartItemData("berry-6in", 0, {})],
        {"berry-6in": sku},
        channel="local",
        fulfillment="pickup",
        channel_fulfillments={"local": {"pickup"}},
    )
    assert zero.lines == ()
    assert zero.issues[0].code == "QUANTITY_LIMIT"


def test_evaluate_items_channel_fulfillment_unavailable_and_empty():
    sku = _spec()
    channel_map = {"local": {"pickup", "local_delivery"}, "express": {"express"}}
    empty = domain.evaluate_items(
        [], {}, channel="local", fulfillment="pickup", channel_fulfillments=channel_map
    )
    assert [i.code for i in empty.issues] == ["CART_EMPTY"]
    assert empty.issues[0].field == "cart"

    mismatch = domain.evaluate_items(
        [domain.CartItemData("loaf-whole", 1, {})],
        {"loaf-whole": _spec_with(sku_id="loaf-whole", channels=frozenset({"express"}), fulfillments=frozenset({"express"}))},
        channel="local",
        fulfillment="pickup",
        channel_fulfillments=channel_map,
    )
    assert mismatch.issues[0].code == "ITEM_CHANNEL_MISMATCH"

    fulfillment_mismatch = domain.evaluate_items(
        [domain.CartItemData("berry-6in", 1, {})],
        {"berry-6in": sku},
        channel="local",
        fulfillment="express",
        channel_fulfillments={"local": {"pickup", "local_delivery"}, "express": {"express"}},
    )
    assert fulfillment_mismatch.issues[0].code == "ITEM_FULFILLMENT_MISMATCH"

    unavailable = domain.evaluate_items(
        [domain.CartItemData("berry-6in", 1, {})],
        {"berry-6in": _spec_with(is_active=False)},
        channel="local",
        fulfillment="pickup",
        channel_fulfillments=channel_map,
    )
    assert unavailable.issues[0].code == "ITEM_UNAVAILABLE"


def _spec_with(**overrides) -> domain.SkuSpec:
    base = _spec()
    return domain.SkuSpec(
        sku_id=overrides.get("sku_id", base.sku_id),
        product_id=base.product_id,
        product_slug=base.product_slug,
        product_name=base.product_name,
        product_category=base.product_category,
        sku_code=base.sku_code,
        spec_label=base.spec_label,
        price_cents=overrides.get("price_cents", base.price_cents),
        image_key=base.image_key,
        fulfillments=overrides.get("fulfillments", base.fulfillments),
        max_per_order=overrides.get("max_per_order", base.max_per_order),
        track_inventory=base.track_inventory,
        is_active=overrides.get("is_active", base.is_active),
        product_is_active=base.product_is_active,
        product_channels=overrides.get("channels", base.product_channels),
        lead_time_days=base.lead_time_days,
        options=base.options,
    )


def test_promotion_totals_and_money_formatting():
    promotion = domain.PromotionSpec("西安鲜作满 ¥268 减 ¥20", 26800, 2000)
    discount, label, progress = domain.compute_promotion(26799, promotion)
    assert discount == 0 and label is None
    assert progress.remaining_cents == 1 and progress.unlocked is False

    discount, label, progress = domain.compute_promotion(48200, promotion)
    assert discount == 2000 and label == promotion.label
    assert progress.remaining_cents == 0 and progress.unlocked is True

    capped_discount, _, _ = domain.compute_promotion(
        500, domain.PromotionSpec("test", 0, 2000)
    )
    assert capped_discount == 500

    lines = (
        domain.QuoteLine(
            sku_id="berry-6in",
            product_id="p-berry",
            product_slug="berry-good-times",
            product_name="莓好时光",
            sku_label="6 英寸",
            image_key="berry",
            quantity=2,
            base_price_cents=23800,
            unit_price_cents=24100,
            line_total_cents=48200,
            customizations=(),
            custom_summary=(),
        ),
    )
    assert domain.compute_totals(lines, shipping_fee_cents=0, discount_cents=2000) == (
        2,
        48200,
        600,
        46200,
    )
    assert domain.format_money(46200) == "¥462"
    assert domain.format_money(105) == "¥1.05"
    assert domain.format_price_delta(300) == "+¥3"
    assert domain.format_price_delta(0) == ""


def test_pick_primary_issue_follows_priority():
    issues = [
        domain.QuoteIssue("SLOT_UNAVAILABLE", "slot"),
        domain.QuoteIssue("CUSTOMIZATION_INVALID", "custom"),
        domain.QuoteIssue("ITEM_UNAVAILABLE", "item"),
    ]
    assert domain.pick_primary_issue(issues).code == "ITEM_UNAVAILABLE"
    assert domain.pick_primary_issue([]) is None


def test_form_rules_match_frontend_messages():
    assert form_rules.validate_contact_name("") == "请填写联系人姓名"
    assert form_rules.validate_contact_name("名" * 21) == "姓名最多 20 个字"
    assert form_rules.validate_contact_name("林小满") is None
    assert form_rules.validate_phone("") == "请填写手机号"
    assert form_rules.validate_phone("12345") == "请输入正确的 11 位手机号"
    assert form_rules.validate_phone("13800000000") is None
    assert form_rules.validate_local_detail("短") == "详细地址至少 5 个字，请写清楼栋或门牌"
    assert form_rules.validate_city("") == "请填写城市"
    assert form_rules.validate_district("") == "请填写区 / 县"
    assert form_rules.validate_express_detail("1234") == "详细地址至少 5 个字"
    assert form_rules.validate_express_detail("字" * 101) == "详细地址最多 100 个字"


def _order(**overrides) -> Order:
    order = Order(
        payment_status="paid",
        production_status="pending",
        fulfillment_status="unfulfilled",
        fulfillment="pickup",
    )
    for key, value in overrides.items():
        setattr(order, key, value)
    return order


def test_state_machine_allows_and_rejects_transitions():
    order = _order()
    validate_admin_transition(order, field="productionStatus", target="in_progress")
    order.production_status = "in_progress"
    validate_admin_transition(order, field="productionStatus", target="ready")
    order.production_status = "ready"
    with pytest.raises(AppError) as exc:
        validate_admin_transition(order, field="productionStatus", target="in_progress")
    assert exc.value.code == "INVALID_TRANSITION"

    validate_admin_transition(order, field="fulfillmentStatus", target="ready_for_pickup")
    order.fulfillment_status = "ready_for_pickup"
    validate_admin_transition(order, field="fulfillmentStatus", target="completed")
    with pytest.raises(AppError):
        validate_admin_transition(order, field="fulfillmentStatus", target="shipped")

    unpaid = _order(payment_status="unpaid")
    with pytest.raises(AppError) as exc:
        validate_admin_transition(unpaid, field="productionStatus", target="in_progress")
    assert exc.value.code == "INVALID_TRANSITION"

    express = _order(fulfillment="express")
    with pytest.raises(AppError) as exc:
        validate_admin_transition(express, field="fulfillmentStatus", target="shipped")
    assert exc.value.code == "VALIDATION_ERROR"
    assert exc.value.field == "trackingNo"
    validate_admin_transition(
        express, field="fulfillmentStatus", target="shipped", tracking_no="SF123"
    )
    with pytest.raises(AppError):
        validate_admin_transition(express, field="fulfillmentStatus", target="out_for_delivery")
