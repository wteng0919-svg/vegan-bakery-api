from __future__ import annotations

from datetime import datetime, timezone

from app.core import clock
from tests.helpers import get_slots


def _slots_by_key(slots):
    return {(s["date"], s["start"]): s for s in slots}


def test_pickup_slots_real_capacity_lead_time_and_weekly_closed(client):
    slots = get_slots(
        client,
        fulfillment="pickup",
        sku_ids="berry-6in",
        date_from="2026-06-16",
        date_to="2026-06-22",
    )
    assert len(slots) == 7 * 4
    by_key = _slots_by_key(slots)

    # 今天（16 日）与 17 日不足莓好时光 2 天预订提前量
    assert by_key[("2026-06-16", "11:00")]["status"] == "closed"
    assert by_key[("2026-06-16", "11:00")]["reason"] == "需提前 2 天预订"
    assert by_key[("2026-06-16", "11:00")]["remaining"] == 0
    assert by_key[("2026-06-17", "14:00")]["status"] == "closed"
    assert by_key[("2026-06-17", "14:00")]["reason"] == "需提前 2 天预订"

    # 18 日起开放，余量来自真实数据库容量
    open_slot = by_key[("2026-06-18", "11:00")]
    assert open_slot["status"] == "open"
    assert open_slot["capacity"] == 6
    assert open_slot["remaining"] == 6
    assert open_slot["id"] == "2026-06-18_1100"
    assert open_slot["label"] == "11:00–12:00"
    assert "reason" not in open_slot

    # 周一店休（22 日）
    monday = by_key[("2026-06-22", "11:00")]
    assert monday["status"] == "closed"
    assert monday["reason"] == "周一店休（演示）"
    assert monday["remaining"] == 0


def test_slots_default_window_and_express_weekend_rules(client):
    default_slots = get_slots(client, fulfillment="pickup", sku_ids="berry-6in")
    assert len(default_slots) == 7 * 4
    assert {s["date"] for s in default_slots} == {
        "2026-06-16",
        "2026-06-17",
        "2026-06-18",
        "2026-06-19",
        "2026-06-20",
        "2026-06-21",
        "2026-06-22",
    }

    express = get_slots(
        client,
        fulfillment="express",
        sku_ids="loaf-whole",
        date_from="2026-06-16",
        date_to="2026-06-22",
    )
    by_date = {s["date"]: s for s in express}
    assert by_date["2026-06-16"]["status"] == "closed"
    assert by_date["2026-06-16"]["reason"] == "需提前 2 天预订"
    assert by_date["2026-06-18"]["status"] == "open"
    assert by_date["2026-06-18"]["id"] == "2026-06-18_ship"
    assert by_date["2026-06-18"]["start"] == ""
    assert by_date["2026-06-18"]["end"] == ""
    assert by_date["2026-06-18"]["label"] == "全天发货"
    assert by_date["2026-06-20"]["status"] == "closed"
    assert by_date["2026-06-20"]["reason"] == "周末不发货（演示）"
    assert by_date["2026-06-21"]["status"] == "closed"
    assert by_date["2026-06-22"]["status"] == "open"


def test_local_delivery_region_capacity_reduction_and_validation(client):
    near = _slots_by_key(
        get_slots(
            client,
            fulfillment="local_delivery",
            sku_ids="forest-6in",
            date_from="2026-06-18",
            date_to="2026-06-18",
            region_id="near",
        )
    )
    south = _slots_by_key(
        get_slots(
            client,
            fulfillment="local_delivery",
            sku_ids="forest-6in",
            date_from="2026-06-18",
            date_to="2026-06-18",
            region_id="south",
        )
    )
    north = _slots_by_key(
        get_slots(
            client,
            fulfillment="local_delivery",
            sku_ids="forest-6in",
            date_from="2026-06-18",
            date_to="2026-06-18",
            region_id="north",
        )
    )
    assert near[("2026-06-18", "14:00")]["capacity"] == 4
    assert near[("2026-06-18", "14:00")]["remaining"] == 4
    assert south[("2026-06-18", "14:00")]["capacity"] == 3
    assert south[("2026-06-18", "14:00")]["remaining"] == 3
    assert north[("2026-06-18", "14:00")]["capacity"] == 2
    assert north[("2026-06-18", "14:00")]["remaining"] == 2

    invalid_region = client.get(
        "/api/v1/availability/slots",
        params={"fulfillment": "local_delivery", "skuIds": "forest-6in", "regionId": "mars"},
    )
    assert invalid_region.status_code == 422
    assert invalid_region.json()["code"] == "REGION_INVALID"
    assert invalid_region.json()["field"] == "regionId"


def test_availability_parameter_validation(client):
    bad_range = client.get(
        "/api/v1/availability/slots",
        params={"fulfillment": "pickup", "from": "2026-06-20", "to": "2026-06-18"},
    )
    assert bad_range.status_code == 422
    assert bad_range.json()["code"] == "VALIDATION_ERROR"
    assert bad_range.json()["field"] == "to"

    bad_date = client.get(
        "/api/v1/availability/slots",
        params={"fulfillment": "pickup", "from": "2026/06/18"},
    )
    assert bad_date.status_code == 422
    assert bad_date.json()["code"] == "VALIDATION_ERROR"
    assert bad_date.json()["field"] == "from"

    bad_fulfillment = client.get(
        "/api/v1/availability/slots", params={"fulfillment": "teleport"}
    )
    assert bad_fulfillment.status_code == 422
    assert bad_fulfillment.json()["code"] == "VALIDATION_ERROR"
    assert bad_fulfillment.json()["field"] == "fulfillment"


def test_today_passed_slots_become_expired(client, monkeypatch):
    later = datetime(2026, 6, 16, 4, 30, tzinfo=timezone.utc)  # 12:30 Asia/Shanghai
    monkeypatch.setattr(clock, "utcnow", lambda: later)
    slots = _slots_by_key(
        get_slots(
            client,
            fulfillment="pickup",
            date_from="2026-06-16",
            date_to="2026-06-16",
        )
    )
    assert slots[("2026-06-16", "11:00")]["status"] == "expired"
    assert slots[("2026-06-16", "11:00")]["reason"] == "时段已过期"
    assert slots[("2026-06-16", "11:00")]["remaining"] == 0
    # 14:00–15:00 尚未过去且无提前量限制
    assert slots[("2026-06-16", "14:00")]["status"] == "open"
    assert slots[("2026-06-16", "14:00")]["remaining"] == 6


def test_slot_id_matches_frontend_contract(client):
    slots = get_slots(
        client,
        fulfillment="pickup",
        sku_ids="lemon-cup",
        date_from="2026-06-18",
        date_to="2026-06-18",
    )
    assert slots[0]["id"] == "2026-06-18_1100"
    assert slots[0]["date"] == "2026-06-18"
    assert slots[0]["start"] == "11:00"
    assert slots[0]["end"] == "12:00"
    assert slots[0]["status"] == "open"
    assert slots[0]["remaining"] == 6
    assert slots[0]["capacity"] == 6
