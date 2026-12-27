"""演示种子数据（与前端 mock 对齐，全部为示例信息）。

⚠️ 这些数据仅用于开发/测试环境初始化，不能当作真实商品、价格、门店或产能。
正式环境由运营通过数据库/管理端维护，种子脚本在 production 下拒绝执行。
"""

from __future__ import annotations

DEMO_NOTE = "演示商品 · 价格、配料、过敏原、储存与保质期均为示例信息"

CATEGORIES = [
    {
        "id": "cake",
        "name": "鲜作蛋糕",
        "description": "西安鲜作 · 预约自取或同城配送",
        "sort_order": 1,
    },
    {
        "id": "dessert",
        "name": "轻盈甜点",
        "description": "西安鲜作 · 单人份或分享装",
        "sort_order": 2,
    },
    {
        "id": "bakery",
        "name": "常温烘焙",
        "description": "适合常温寄送的烘焙好物",
        "sort_order": 3,
    },
]


def _text_option(
    key: str,
    label: str,
    group: str,
    max_length: int,
    placeholder: str,
    help_text: str,
) -> dict:
    return {
        "key": key,
        "type": "text",
        "label": label,
        "group": group,
        "max_length": max_length,
        "placeholder": placeholder,
        "help_text": help_text,
        "default_value": "",
        "required": False,
        "choices": [],
    }


def _note_option(placeholder: str) -> dict:
    return _text_option(
        "note",
        "订单备注",
        "note",
        60,
        placeholder,
        "给烘焙师的小纸条（选填，最多 60 字）",
    )


def _choice_option(
    key: str,
    label: str,
    group: str,
    default_value: str,
    choices: list[dict],
    help_text: str | None = None,
    required: bool = False,
) -> dict:
    return {
        "key": key,
        "type": "choice",
        "label": label,
        "group": group,
        "help_text": help_text,
        "default_value": default_value,
        "required": required,
        "max_length": None,
        "placeholder": None,
        "choices": choices,
    }


def _choice(value: str, label: str, price_delta_cents: int, hint: str | None = None) -> dict:
    return {
        "value": value,
        "label": label,
        "price_delta_cents": price_delta_cents,
        "hint": hint,
    }


PRODUCTS = [
    {
        "id": "p-berry",
        "slug": "berry-good-times",
        "name": "莓好时光",
        "category_id": "cake",
        "tagline": "当季莓果 × 香草蛋糕胚 × 轻盈植物奶油",
        "description": "松软的香草蛋糕胚夹入当季莓果与慢慢熬煮的莓果酱，外层抹上轻盈的椰子油基植物奶油，酸甜平衡，是适合生日与相聚的温柔主角。",
        "story": "我们把莓果熬到刚刚浓稠，保留一点果粒的嚼劲；植物奶油打发得轻一些，让每一口都不厚重。",
        "ingredients": [
            "低筋小麦粉",
            "有机豆浆",
            "非转基因菜籽油",
            "蔗糖",
            "香草荚",
            "当季混合莓果（草莓、蓝莓、树莓）",
            "椰子油基植物奶油",
            "鲜榨柠檬汁",
            "海盐",
        ],
        "allergens": ["小麦（麸质）", "大豆", "同一厨房可能接触坚果与芝麻（演示提示）"],
        "storage": "0–4℃ 冷藏保存，避免反复回温",
        "shelf_life": "冷藏建议 2 日内享用（演示信息）",
        "lead_time_days": 2,
        "badge": "人气生日款",
        "channels": ["local"],
        "image_key": "berry",
        "highlights": ["当季莓果与自制果酱", "椰子油基植物奶油", "6 英寸 · 4–6 人分享"],
        "demo_note": DEMO_NOTE,
        "sort_order": 1,
        "skus": [
            {
                "id": "berry-6in",
                "code": "SY-BERRY-6",
                "spec_label": "6 英寸 · 约 4–6 人分享",
                "price_cents": 23800,
                "image_key": "berry",
                "fulfillments": ["pickup", "local_delivery"],
                "max_per_order": 2,
                "track_inventory": False,
                "sort_order": 1,
                "customizations": [
                    _text_option(
                        "plaque",
                        "生日牌文字",
                        "cake",
                        12,
                        "例如：小满 生日快乐",
                        "最多 12 个字；不填则不放生日牌",
                    ),
                    _choice_option(
                        "candles",
                        "蜡烛搭配",
                        "cake",
                        "classic",
                        [
                            _choice("classic", "原色细蜡烛 · 6 支", 0),
                            _choice("star", "星星蜡烛 · 6 支", 300, "价差 +¥3"),
                            _choice("none", "不需要蜡烛", 0),
                        ],
                    ),
                    _text_option(
                        "card",
                        "贺卡留言",
                        "gift",
                        40,
                        "想对寿星说的话（选填）",
                        "手写在小卡片上，最多 40 个字",
                    ),
                    _note_option("例如：少甜、写字要求等（选填）"),
                ],
            }
        ],
    },
    {
        "id": "p-forest",
        "slug": "forest-cocoa",
        "name": "森林可可",
        "category_id": "cake",
        "tagline": "浓郁可可 × 烘烤榛子 × 丝滑甘纳许",
        "description": "可可蛋糕胚刷上可可糖浆，叠入丝滑的植物基甘纳许与烘烤榛子碎，入口先是可可的微苦，再慢慢回甜，是给可可爱好者的认真款待。",
        "story": "可可的香气需要一点耐心。我们让蛋糕胚充分吸收可可糖浆，再撒上现烤榛子碎，让绵密里多一层脆香。",
        "ingredients": [
            "低筋小麦粉",
            "有机豆浆",
            "可可粉",
            "70% 黑巧克力（演示用植物基）",
            "椰子油基植物奶油",
            "蔗糖",
            "榛子碎",
            "亚麻籽粉",
            "泡打粉",
            "海盐",
        ],
        "allergens": ["小麦（麸质）", "大豆", "榛子（坚果）"],
        "storage": "0–4℃ 冷藏保存，避免反复回温",
        "shelf_life": "冷藏建议 2 日内享用（演示信息）",
        "lead_time_days": 2,
        "badge": "浓郁可可",
        "channels": ["local"],
        "image_key": "chocolate",
        "highlights": ["双重可可层次", "现烤榛子碎", "6 英寸 · 4–6 人分享"],
        "demo_note": DEMO_NOTE,
        "sort_order": 2,
        "skus": [
            {
                "id": "forest-6in",
                "code": "SY-FOREST-6",
                "spec_label": "6 英寸 · 约 4–6 人分享",
                "price_cents": 25800,
                "image_key": "chocolate",
                "fulfillments": ["pickup", "local_delivery"],
                "max_per_order": 2,
                "track_inventory": False,
                "sort_order": 1,
                "customizations": [
                    _text_option(
                        "plaque",
                        "生日牌文字",
                        "cake",
                        12,
                        "例如：小满 生日快乐",
                        "最多 12 个字；不填则不放生日牌",
                    ),
                    _choice_option(
                        "candles",
                        "蜡烛搭配",
                        "cake",
                        "classic",
                        [
                            _choice("classic", "可可色细蜡烛 · 6 支", 0),
                            _choice("star", "金色星星蜡烛 · 6 支", 400, "价差 +¥4"),
                            _choice("none", "不需要蜡烛", 0),
                        ],
                    ),
                    _text_option(
                        "card",
                        "贺卡留言",
                        "gift",
                        40,
                        "想对寿星说的话（选填）",
                        "手写在小卡片上，最多 40 个字",
                    ),
                    _note_option("例如：少甜、写字要求等（选填）"),
                ],
            }
        ],
    },
    {
        "id": "p-lemon",
        "slug": "lemon-cloud",
        "name": "柠檬云朵",
        "category_id": "dessert",
        "tagline": "鲜榨柠檬 × 燕麦奶慕斯 × 杏仁酥底",
        "description": "鲜榨柠檬凝乳铺在杏仁酥底上，再盖一层像云朵一样的燕麦奶慕斯，顶上轻轻炙烤出焦糖色，清爽酸甜，适合一个人的下午茶。",
        "story": "像一小朵落在盘子里的云。柠檬的酸被植物奶慕斯轻轻托住，吃完嘴里是干净的柑橘香。",
        "ingredients": [
            "燕麦奶",
            "椰子油基植物奶油",
            "鲜榨柠檬汁",
            "柠檬皮屑",
            "杏仁粉",
            "低筋小麦粉",
            "蔗糖",
            "海盐",
            "寒天（植物凝固剂）",
        ],
        "allergens": ["杏仁（坚果）", "燕麦（可能含麸质）", "小麦（麸质）"],
        "storage": "0–4℃ 冷藏保存",
        "shelf_life": "冷藏建议 24 小时内享用（演示信息）",
        "lead_time_days": 1,
        "badge": "清新酸甜",
        "channels": ["local"],
        "image_key": "lemon",
        "highlights": ["鲜榨柠檬凝乳", "燕麦奶云朵慕斯", "单人份 · 约 180g"],
        "demo_note": DEMO_NOTE,
        "sort_order": 3,
        "skus": [
            {
                "id": "lemon-cup",
                "code": "SY-LEMON-1",
                "spec_label": "单人份 · 约 180g",
                "price_cents": 3200,
                "image_key": "lemon",
                "fulfillments": ["pickup", "local_delivery"],
                "max_per_order": 6,
                "track_inventory": False,
                "sort_order": 1,
                "customizations": [
                    _choice_option(
                        "packaging",
                        "包装方式",
                        "gift",
                        "simple",
                        [
                            _choice("simple", "简约纸盒", 0),
                            _choice("gift", "手作礼盒 + 麻绳", 200, "价差 +¥2"),
                        ],
                    ),
                    _text_option(
                        "card",
                        "贺卡留言",
                        "gift",
                        40,
                        "写一句想说的话（选填）",
                        "随盒手写小卡片，最多 40 个字",
                    ),
                    _note_option("例如：需要几把叉子、取货时间等（选填）"),
                ],
            }
        ],
    },
    {
        "id": "p-loaf",
        "slug": "cocoa-banana-loaf",
        "name": "可可香蕉磅蛋糕",
        "category_id": "bakery",
        "tagline": "熟成香蕉 × 可可 × 初榨椰子油，常温好滋味",
        "description": "等香蕉熟到表皮带一点斑点，再与可可粉、初榨椰子油和燕麦奶慢慢拌匀。口感湿润绵密，不依赖冷藏运输，适合寄给远方的朋友或留作早餐与下午茶。",
        "story": "这是为“远一点也想吃到素屿·暖焙”准备的常温款。目前处于待真实寄样确认阶段，正式上架前会根据实际测试更新储存与保质期说明。",
        "ingredients": [
            "熟成香蕉",
            "低筋小麦粉",
            "可可粉",
            "初榨椰子油",
            "燕麦奶",
            "蔗糖",
            "亚麻籽粉",
            "泡打粉",
            "海盐",
            "70% 黑巧克力滴",
        ],
        "allergens": ["小麦（麸质）", "燕麦（可能含麸质）", "处理设备可能接触坚果与芝麻（演示）"],
        "storage": "阴凉干燥处密封保存，避免阳光直射（演示）",
        "shelf_life": "待寄样确认；演示信息为常温密封约 5 日，非正式保质承诺",
        "lead_time_days": 2,
        "badge": "待真实寄样确认",
        "channels": ["express"],
        "image_key": "loaf",
        "highlights": ["熟成香蕉与可可", "适合常温运输", "整条约 350g · 可切片分享"],
        "demo_note": "演示商品 · 待真实寄样确认，仅作常温寄送流程演示；价格、保质期与寄送规则均为示例信息",
        "sort_order": 4,
        "skus": [
            {
                "id": "loaf-whole",
                "code": "SY-LOAF-350",
                "spec_label": "整条 · 约 350g（可切 8 片）",
                "price_cents": 5800,
                "image_key": "loaf",
                "fulfillments": ["express"],
                "max_per_order": 5,
                "track_inventory": True,
                "sort_order": 1,
                "customizations": [
                    _choice_option(
                        "slices",
                        "切片服务",
                        "service",
                        "whole",
                        [
                            _choice("whole", "整条不切", 0),
                            _choice("sliced", "切片 8 片 · 独立油纸", 0),
                        ],
                    ),
                    _choice_option(
                        "packaging",
                        "包装方式",
                        "gift",
                        "standard",
                        [
                            _choice("standard", "常温寄送纸盒", 0),
                            _choice("gift", "礼赠纸盒 + 手作吊牌", 300, "价差 +¥3"),
                        ],
                    ),
                    _text_option(
                        "card",
                        "贺卡留言",
                        "gift",
                        50,
                        "写一句随箱问候（选填）",
                        "手写小卡片随箱寄出，最多 50 个字",
                    ),
                    _note_option("例如：寄送备注（选填）"),
                ],
            }
        ],
    },
]

FULFILLMENT_METHODS = [
    {
        "fulfillment": "pickup",
        "channel": "local",
        "label": "到店自取",
        "short_label": "自取",
        "description": "到素屿·暖焙 西安演示店，在预约时段取走新鲜手作。",
        "fee_note": "免配送费",
        "schedule_title": "选择可取日期与时段",
        "schedule_hint": "请按预约时段到店，门店周一店休（演示）。",
        "submit_label": "提交自取订单",
        "shipping_fee_cents": 0,
        "shipping_label": "到店自取 · 免配送费",
        "ship_note": None,
    },
    {
        "fulfillment": "local_delivery",
        "channel": "local",
        "label": "西安同城配送",
        "short_label": "同城配送",
        "description": "按演示片区预约配送日期与时段，配送费依据片区规则计算。",
        "fee_note": "配送费按片区计算",
        "schedule_title": "选择配送日期与时段",
        "schedule_hint": "不同片区的配送费与时段余量不同。",
        "submit_label": "提交配送订单",
        "shipping_fee_cents": 0,
        "shipping_label": "",
        "ship_note": None,
    },
    {
        "fulfillment": "express",
        "channel": "express",
        "label": "全国快递",
        "short_label": "全国快递",
        "description": "全国快递 · 仅寄送适合运输的常温商品。",
        "fee_note": "模拟运费 ¥12",
        "schedule_title": "选择预计发货日期",
        "schedule_hint": "所选日期为预计发货日，不是到达日期；不承诺固定到达时间。",
        "submit_label": "提交寄送订单",
        "shipping_fee_cents": 1200,
        "shipping_label": "全国快递模拟运费",
        "ship_note": "所选日期为预计发货日，不是到达日期；不承诺固定到达时间（演示）。",
    },
]

DEMO_STORE = {
    "id": "xian-demo-store",
    "code": "XIAN-DEMO",
    "name": "素屿·暖焙 西安演示店",
    "address": "西安市 · 演示街区 1 号（虚构地址，非真实门店）",
    "hours": "10:00–19:00（演示）",
    "phone": "029-0000 0000（演示占位）",
    "city_label": "演示市",
    "closed_note": "每周一店休（演示）",
}

DELIVERY_REGIONS = [
    {
        "id": "near",
        "name": "演示片区 · 近程",
        "short_name": "近程演示片区",
        "description": "门店周边虚构范围（演示，非真实配送范围）",
        "fee_cents": 600,
        "capacity_reduction": 0,
        "sort_order": 1,
    },
    {
        "id": "south",
        "name": "演示片区 · 城南",
        "short_name": "城南演示片区",
        "description": "虚构演示片区，仅用于展示不同运费与时段余量",
        "fee_cents": 1000,
        "capacity_reduction": 1,
        "sort_order": 2,
    },
    {
        "id": "north",
        "name": "演示片区 · 城北",
        "short_name": "城北演示片区",
        "description": "虚构演示片区，仅用于展示不同运费与时段余量",
        "fee_cents": 1500,
        "capacity_reduction": 2,
        "sort_order": 3,
    },
]

PROMOTION_RULES = [
    {
        "channel": "local",
        "label": "西安鲜作满 ¥268 减 ¥20",
        "threshold_cents": 26800,
        "discount_cents": 2000,
    },
    {
        "channel": "express",
        "label": "全国寄送满 ¥120 减 ¥10",
        "threshold_cents": 12000,
        "discount_cents": 1000,
    },
]

SLOT_TEMPLATES = [
    # pickup
    {"fulfillment": "pickup", "start_time": "11:00", "end_time": "12:00", "label": "11:00–12:00", "default_capacity": 6, "sort_order": 1},
    {"fulfillment": "pickup", "start_time": "14:00", "end_time": "15:00", "label": "14:00–15:00", "default_capacity": 6, "sort_order": 2},
    {"fulfillment": "pickup", "start_time": "16:00", "end_time": "17:00", "label": "16:00–17:00", "default_capacity": 6, "sort_order": 3},
    {"fulfillment": "pickup", "start_time": "18:00", "end_time": "19:00", "label": "18:00–19:00", "default_capacity": 6, "sort_order": 4},
    # local_delivery
    {"fulfillment": "local_delivery", "start_time": "10:00", "end_time": "12:00", "label": "10:00–12:00", "default_capacity": 4, "sort_order": 1},
    {"fulfillment": "local_delivery", "start_time": "14:00", "end_time": "16:00", "label": "14:00–16:00", "default_capacity": 4, "sort_order": 2},
    {"fulfillment": "local_delivery", "start_time": "16:00", "end_time": "18:00", "label": "16:00–18:00", "default_capacity": 4, "sort_order": 3},
    {"fulfillment": "local_delivery", "start_time": "18:00", "end_time": "20:00", "label": "18:00–20:00", "default_capacity": 4, "sort_order": 4},
    # express
    {"fulfillment": "express", "start_time": "", "end_time": "", "label": "全天发货", "default_capacity": 6, "sort_order": 1},
]

# weekday: 0=周日 … 6=周六
CALENDAR_RULES = [
    {"channel": "local", "weekday": 1, "is_open": False, "reason": "周一店休（演示）"},
    {"channel": "express", "weekday": 0, "is_open": False, "reason": "周末不发货（演示）"},
    {"channel": "express", "weekday": 6, "is_open": False, "reason": "周末不发货（演示）"},
]

EXPRESS_PROVINCES = [
    "北京市", "天津市", "河北省", "山西省", "内蒙古自治区", "辽宁省", "吉林省", "黑龙江省",
    "上海市", "江苏省", "浙江省", "安徽省", "福建省", "江西省", "山东省", "河南省",
    "湖北省", "湖南省", "广东省", "广西壮族自治区", "海南省", "重庆市", "四川省", "贵州省",
    "云南省", "西藏自治区", "陕西省", "甘肃省", "青海省", "宁夏回族自治区", "新疆维吾尔自治区",
]

CANCEL_POLICY_FULL = (
    "待支付订单可随时取消，不产生任何扣款；演示支付成功后订单进入备货与制作排期，"
    "暂不支持在线取消或退款；如遇问题，请在正式营业场景下联系门店处理。"
    "本页面所有支付与退款均为前端模拟，不会真实扣款。"
)
CANCEL_POLICY_SHORT = (
    "提交订单后会为你预占所选时段与库存，请在预占到期前完成支付；"
    "超时未支付将自动取消并释放预占名额与库存。"
)

SETTINGS = {
    "cancel_policy_full": CANCEL_POLICY_FULL,
    "cancel_policy_short": CANCEL_POLICY_SHORT,
}

# 演示容量默认值（仅种子脚本使用，运营可在后台调整）：
# 每个 SKU 每天每履约方式的制作/交付/发货能力，以及首批可售库存。
DEMO_SKU_DAILY_CAPACITY_LOCAL = 20
DEMO_SKU_DAILY_CAPACITY_EXPRESS = 10
DEMO_INITIAL_INVENTORY = 50
