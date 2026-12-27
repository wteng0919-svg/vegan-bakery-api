"""结算领域纯规则：定制项校验/价差、限购、满减、金额与 issue 优先级。

本模块不依赖数据库或 FastAPI，便于单元测试；所有金额均为整数「分」。
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

MAX_CART_LINES = 20


@dataclass(frozen=True)
class ChoiceSpec:
    value: str
    label: str
    price_delta_cents: int
    hint: str | None = None


@dataclass(frozen=True)
class OptionSpec:
    key: str
    type: str  # text | choice
    label: str
    group: str
    help_text: str | None = None
    required: bool = False
    max_length: int | None = None
    placeholder: str | None = None
    default_value: str = ""
    choices: tuple[ChoiceSpec, ...] = ()


@dataclass(frozen=True)
class SkuSpec:
    sku_id: str
    product_id: str
    product_slug: str
    product_name: str
    product_category: str
    sku_code: str
    spec_label: str
    price_cents: int
    image_key: str
    fulfillments: frozenset[str]
    max_per_order: int
    track_inventory: bool
    is_active: bool
    product_is_active: bool
    product_channels: frozenset[str]
    lead_time_days: int
    options: tuple[OptionSpec, ...] = ()
    image_url: str | None = None


@dataclass(frozen=True)
class CartItemData:
    sku_id: str
    quantity: int
    customizations: Mapping[str, str]


@dataclass(frozen=True)
class ResolvedCustomizationLine:
    option_id: str
    label: str
    value: str
    display_value: str
    price_delta_cents: int


@dataclass(frozen=True)
class SelectionResult:
    customizations: dict[str, str]
    lines: tuple[ResolvedCustomizationLine, ...]
    custom_summary: tuple[str, ...]
    delta_cents: int
    unit_price_cents: int


@dataclass(frozen=True)
class QuoteIssue:
    code: str
    message: str
    field: str | None = None
    sku_id: str | None = None


@dataclass(frozen=True)
class QuoteLine:
    sku_id: str
    product_id: str
    product_slug: str
    product_name: str
    sku_label: str
    image_key: str
    quantity: int
    base_price_cents: int
    unit_price_cents: int
    line_total_cents: int
    customizations: tuple[ResolvedCustomizationLine, ...]
    custom_summary: tuple[str, ...]
    track_inventory: bool = False
    image_url: str | None = None


@dataclass(frozen=True)
class ItemEvaluation:
    lines: tuple[QuoteLine, ...]
    issues: tuple[QuoteIssue, ...]
    total_quantity: int


@dataclass(frozen=True)
class PromotionSpec:
    label: str
    threshold_cents: int
    discount_cents: int


@dataclass(frozen=True)
class PromotionProgress:
    label: str
    threshold_cents: int
    discount_cents: int
    remaining_cents: int
    unlocked: bool


ISSUE_PRIORITY = (
    "CART_EMPTY",
    "ITEM_UNAVAILABLE",
    "ITEM_CHANNEL_MISMATCH",
    "ITEM_FULFILLMENT_MISMATCH",
    "FULFILLMENT_INVALID",
    "QUANTITY_LIMIT",
    "CUSTOMIZATION_INVALID",
    "REGION_REQUIRED",
    "REGION_INVALID",
    "SLOT_REQUIRED",
    "SLOT_INVALID",
    "SLOT_UNAVAILABLE",
)


def format_money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    absolute = abs(int(cents))
    yuan, fen = divmod(absolute, 100)
    if fen == 0:
        return f"{sign}¥{yuan:,}"
    return f"{sign}¥{yuan:,}.{fen:02d}"


def format_price_delta(cents: int) -> str:
    if cents == 0:
        return ""
    sign = "+" if cents > 0 else "-"
    return f"{sign}{format_money(abs(cents))}"


def _find_choice(option: OptionSpec, value: str) -> ChoiceSpec | None:
    for choice in option.choices:
        if choice.value == value:
            return choice
    return None


def normalize_customizations(spec: SkuSpec, raw_input: Mapping[str, str] | None) -> dict[str, str]:
    source = raw_input or {}
    result: dict[str, str] = {}
    for option in spec.options:
        raw = source.get(option.key)
        if option.type == "choice":
            value = raw if isinstance(raw, str) else ""
            result[option.key] = value if _find_choice(option, value) else option.default_value
        else:
            if isinstance(raw, str):
                result[option.key] = raw.strip()
            else:
                result[option.key] = option.default_value or ""
    return result


def validate_customizations(spec: SkuSpec, raw_input: Mapping[str, str] | None) -> list[tuple[str, str]]:
    issues: list[tuple[str, str]] = []
    source = raw_input or {}
    for option in spec.options:
        raw = source.get(option.key)
        if option.type == "choice":
            value = raw if isinstance(raw, str) else ""
            if not value:
                if option.required:
                    issues.append((option.key, f"请选择{option.label}"))
                continue
            if _find_choice(option, value) is None:
                issues.append((option.key, f"{option.label}的选项无效，请重新选择"))
        else:
            value = raw.strip() if isinstance(raw, str) else ""
            if option.required and not value:
                issues.append((option.key, f"请填写{option.label}"))
                continue
            if option.max_length is not None and len(value) > option.max_length:
                issues.append((option.key, f"{option.label}最多 {option.max_length} 个字"))
    return issues


def calculate_selection(spec: SkuSpec, raw_input: Mapping[str, str] | None) -> SelectionResult:
    normalized = normalize_customizations(spec, raw_input)
    lines: list[ResolvedCustomizationLine] = []
    delta_cents = 0
    for option in spec.options:
        value = normalized.get(option.key, "")
        if option.type == "choice":
            choice = _find_choice(option, value)
            if choice is None:
                continue
            delta_cents += choice.price_delta_cents
            lines.append(
                ResolvedCustomizationLine(
                    option_id=option.key,
                    label=option.label,
                    value=choice.value,
                    display_value=choice.label,
                    price_delta_cents=choice.price_delta_cents,
                )
            )
        elif value:
            lines.append(
                ResolvedCustomizationLine(
                    option_id=option.key,
                    label=option.label,
                    value=value,
                    display_value=value,
                    price_delta_cents=0,
                )
            )
    summary = tuple(
        f"{line.label}：{line.display_value}"
        + (f"（{format_price_delta(line.price_delta_cents)}）" if line.price_delta_cents else "")
        for line in lines
    )
    return SelectionResult(
        customizations=normalized,
        lines=tuple(lines),
        custom_summary=summary,
        delta_cents=delta_cents,
        unit_price_cents=spec.price_cents + delta_cents,
    )


def evaluate_items(
    items: Sequence[CartItemData],
    skus: Mapping[str, SkuSpec],
    *,
    channel: str,
    fulfillment: str,
    channel_fulfillments: Mapping[str, Collection[str]],
) -> ItemEvaluation:
    issues: list[QuoteIssue] = []
    lines: list[QuoteLine] = []

    if not items:
        issues.append(QuoteIssue("CART_EMPTY", "购物袋还是空的，请先挑选喜欢的烘焙", field="cart"))
        return ItemEvaluation(lines=(), issues=tuple(issues), total_quantity=0)

    for item in items:
        sku = skus.get(item.sku_id)
        if sku is None or not sku.is_active or not sku.product_is_active:
            issues.append(
                QuoteIssue(
                    "ITEM_UNAVAILABLE",
                    "购物袋中有商品已下架，请移除后重试",
                    field=f"item:{item.sku_id}",
                    sku_id=item.sku_id,
                )
            )
            continue

        allowed_for_channel = set(channel_fulfillments.get(channel, ()))
        in_channel = channel in sku.product_channels and any(
            f in allowed_for_channel for f in sku.fulfillments
        )
        if not in_channel:
            issues.append(
                QuoteIssue(
                    "ITEM_CHANNEL_MISMATCH",
                    f"「{sku.product_name}」不在当前销售通道中，请移除后再结算",
                    field=f"item:{sku.sku_id}",
                    sku_id=sku.sku_id,
                )
            )
            continue

        if fulfillment not in sku.fulfillments:
            issues.append(
                QuoteIssue(
                    "ITEM_FULFILLMENT_MISMATCH",
                    f"「{sku.product_name}」不支持所选的履约方式，请更换履约方式或移除商品",
                    field=f"item:{sku.sku_id}",
                    sku_id=sku.sku_id,
                )
            )
            continue

        raw_quantity = item.quantity
        if raw_quantity < 1:
            issues.append(
                QuoteIssue(
                    "QUANTITY_LIMIT",
                    f"「{sku.product_name}」数量至少为 1 件",
                    field=f"quantity:{sku.sku_id}",
                    sku_id=sku.sku_id,
                )
            )
            continue

        quantity = raw_quantity
        if quantity > sku.max_per_order:
            quantity = sku.max_per_order
            issues.append(
                QuoteIssue(
                    "QUANTITY_LIMIT",
                    f"「{sku.product_name}」每单限购 {sku.max_per_order} 件，请调整数量",
                    field=f"quantity:{sku.sku_id}",
                    sku_id=sku.sku_id,
                )
            )

        for option_key, message in validate_customizations(sku, item.customizations):
            issues.append(
                QuoteIssue(
                    "CUSTOMIZATION_INVALID",
                    f"「{sku.product_name}」{message}",
                    field=f"custom:{sku.sku_id}:{option_key}",
                    sku_id=sku.sku_id,
                )
            )

        selection = calculate_selection(sku, item.customizations)
        lines.append(
            QuoteLine(
                sku_id=sku.sku_id,
                product_id=sku.product_id,
                product_slug=sku.product_slug,
                product_name=sku.product_name,
                sku_label=sku.spec_label,
                image_key=sku.image_key,
                quantity=quantity,
                base_price_cents=sku.price_cents,
                unit_price_cents=selection.unit_price_cents,
                line_total_cents=selection.unit_price_cents * quantity,
                customizations=selection.lines,
                custom_summary=selection.custom_summary,
                track_inventory=sku.track_inventory,
                image_url=sku.image_url,
            )
        )

    # 每单限购：同一 SKU 跨越多个定制行合计也不能超过 maxPerOrder
    totals_by_sku: dict[str, int] = {}
    for line in lines:
        totals_by_sku[line.sku_id] = totals_by_sku.get(line.sku_id, 0) + line.quantity
    for sku_id, total in totals_by_sku.items():
        sku = skus[sku_id]
        if total > sku.max_per_order and len([l for l in lines if l.sku_id == sku_id]) > 1:
            issues.append(
                QuoteIssue(
                    "QUANTITY_LIMIT",
                    f"「{sku.product_name}」每单限购 {sku.max_per_order} 件，请调整数量",
                    field=f"quantity:{sku.sku_id}",
                    sku_id=sku.sku_id,
                )
            )

    return ItemEvaluation(
        lines=tuple(lines), issues=tuple(issues), total_quantity=sum(l.quantity for l in lines)
    )


def compute_promotion(
    items_subtotal_cents: int, promotion: PromotionSpec | None
) -> tuple[int, str | None, PromotionProgress]:
    if promotion is None:
        return (
            0,
            None,
            PromotionProgress(
                label="", threshold_cents=0, discount_cents=0, remaining_cents=0, unlocked=False
            ),
        )
    if items_subtotal_cents >= promotion.threshold_cents:
        discount = min(promotion.discount_cents, items_subtotal_cents)
    else:
        discount = 0
    progress = PromotionProgress(
        label=promotion.label,
        threshold_cents=promotion.threshold_cents,
        discount_cents=promotion.discount_cents,
        remaining_cents=max(0, promotion.threshold_cents - items_subtotal_cents),
        unlocked=discount > 0,
    )
    return discount, (promotion.label if discount > 0 else None), progress


def compute_totals(
    lines: Sequence[QuoteLine], shipping_fee_cents: int, discount_cents: int
) -> tuple[int, int, int, int]:
    item_count = sum(line.quantity for line in lines)
    items_subtotal = sum(line.line_total_cents for line in lines)
    customization_total = sum(
        (line.unit_price_cents - line.base_price_cents) * line.quantity for line in lines
    )
    total = max(0, items_subtotal - discount_cents + shipping_fee_cents)
    return item_count, items_subtotal, customization_total, total


def pick_primary_issue(issues: Sequence[QuoteIssue]) -> QuoteIssue | None:
    for code in ISSUE_PRIORITY:
        for issue in issues:
            if issue.code == code:
                return issue
    return issues[0] if issues else None
