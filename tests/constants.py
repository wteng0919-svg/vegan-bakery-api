from datetime import date, datetime, timezone

# 固定测试时间：2026-06-16 10:00 Asia/Shanghai（周二）
FIXED_NOW = datetime(2026, 6, 16, 2, 0, 0, tzinfo=timezone.utc)
FIXED_TODAY = date(2026, 6, 16)

PICKUP_SLOT = "2026-06-18_1100"  # 周四 11:00–12:00（莓好时光需提前 2 天）
PICKUP_SLOT_ALT = "2026-06-18_1400"
DELIVERY_SLOT = "2026-06-18_1400"
EXPRESS_SLOT = "2026-06-18_ship"
