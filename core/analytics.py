from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from core.storage import DiaperStorage


def get_target_price(canonical_id: str, settings: dict[str, Any], diaper_type: str = "tape") -> float:
    cfg = settings.get("target_unit_prices_hkd", {})
    overrides = cfg.get("overrides", {})
    if canonical_id in overrides:
        return float(overrides[canonical_id])
    if diaper_type == "pants":
        return float(cfg.get("default_pants", 2.50))
    return float(cfg.get("default_tape", 2.00))


def classify_deal(unit_price: float, target_price: float, atl_price: Optional[float]) -> tuple[str, str]:
    """Return (rating_code, display_badge)."""
    if atl_price is not None and unit_price <= atl_price + 1e-6 and unit_price <= target_price + 1e-6:
        return "atl_deal", "🔥 歷史新低"
    if unit_price <= target_price + 1e-6:
        return "great_deal", "🟢 強烈建議囤貨"
    if unit_price <= target_price * 1.25:
        return "normal", "🟡 正常市價"
    return "expensive", "🔴 偏貴／正價"


def build_analytics_and_exports(
    storage: DiaperStorage,
    settings: dict[str, Any],
    shipping_rules: dict[str, Any],
    docs_data_dir: str | Path,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Compute historical stats, deal ratings, alerts, and write docs/data/latest.json + history.json."""
    latest_run = storage.get_latest_run()
    if not latest_run:
        raise RuntimeError("No scrape run available in SQLite database.")

    items = storage.get_run_snapshots(latest_run["id"])
    history_map = storage.get_daily_min_history()

    # Compute per-canonical stats
    canonical_stats: dict[str, dict[str, Any]] = {}
    label_map: dict[str, str] = {}
    type_map: dict[str, str] = {}
    for item in items:
        cid = item["canonical_id"]
        label_map[cid] = f"{item['brand_display']} {item['series_display']} ({item['size']})"
        type_map[cid] = item["diaper_type"]

    all_cids = set(history_map.keys()) | set(label_map.keys())
    for cid in sorted(all_cids):
        series = history_map.get(cid, [])
        prices = [p["min_unit_price"] for p in series]
        atl = min(prices) if prices else None
        avg_7d = round(sum(prices[-7:]) / len(prices[-7:]), 4) if prices else None
        avg_30d = round(sum(prices[-30:]) / len(prices[-30:]), 4) if prices else None
        today_min = prices[-1] if prices else None
        dod_pct: Optional[float] = None
        if len(prices) >= 2 and prices[-2] > 0:
            dod_pct = round((prices[-1] - prices[-2]) / prices[-2] * 100.0, 2)
        target_p = get_target_price(cid, settings, diaper_type=type_map.get(cid, "tape"))

        canonical_stats[cid] = {
            "canonical_id": cid,
            "display_name": label_map.get(cid, cid),
            "target_price": target_p,
            "today_min": today_min,
            "avg_7d": avg_7d,
            "avg_30d": avg_30d,
            "atl_price": atl,
            "dod_change_pct": dod_pct,
            "history_points": len(series),
        }

    valid_items: list[dict[str, Any]] = []
    review_items: list[dict[str, Any]] = []
    alerts: list[dict[str, Any]] = []

    for item in items:
        cid = item["canonical_id"]
        st = canonical_stats.get(cid, {})
        target_p = st.get("target_price", get_target_price(cid, settings, item["diaper_type"]))
        atl_p = st.get("atl_price")
        item["target_price"] = target_p
        item["atl_price"] = atl_p

        if item["needs_review"] or item.get("unit_price_pure") is None:
            item["deal_code"] = "review"
            item["deal_rating"] = "⚠️ 待審核"
            review_items.append(item)
            continue

        code, badge = classify_deal(float(item["unit_price_pure"]), target_p, atl_p)
        item["deal_code"] = code
        item["deal_rating"] = badge
        valid_items.append(item)

        if item["in_stock"] and code in ("atl_deal", "great_deal"):
            alerts.append(
                {
                    "canonical_id": cid,
                    "display_name": label_map.get(cid, cid),
                    "merchant_name": item["merchant_name"],
                    "raw_title": item["raw_title"],
                    "unit_price_pure": item["unit_price_pure"],
                    "effective_total_price": item["effective_total_price"],
                    "total_pieces": item["total_pieces"],
                    "target_price": target_p,
                    "atl_price": atl_p,
                    "deal_code": code,
                    "deal_rating": badge,
                    "promo_note": item.get("promo_note", ""),
                    "url": item.get("url", ""),
                }
            )

    valid_items.sort(key=lambda x: (x["unit_price_pure"] if x["unit_price_pure"] is not None else 999, not x["in_stock"]))
    alerts.sort(key=lambda x: x["unit_price_pure"])

    in_stock_valid = [i for i in valid_items if i["in_stock"]]
    cheapest = in_stock_valid[0] if in_stock_valid else (valid_items[0] if valid_items else None)

    kpi = {
        "lowest_unit_price": cheapest["unit_price_pure"] if cheapest else None,
        "lowest_brand": cheapest["brand_display"] if cheapest else "",
        "lowest_series": cheapest["series_display"] if cheapest else "",
        "lowest_merchant": cheapest["merchant_name"] if cheapest else "",
        "lowest_pack_type": cheapest["pack_type"] if cheapest else "",
        "deal_alert_count": len(alerts),
        "valid_sku_count": len(valid_items),
        "review_item_count": len(review_items),
        "canonical_model_count": len({i["canonical_id"] for i in valid_items}),
        "last_updated_hkt": latest_run["run_timestamp"],
        "run_date": latest_run["run_date"],
    }

    latest_payload = {
        "kpi": kpi,
        "platform_statuses": latest_run["platform_statuses"],
        "shipping_rules": shipping_rules,
        "canonical_summary": list(canonical_stats.values()),
        "items": valid_items,
        "needs_review_items": review_items,
    }

    history_payload = {
        "generated_at": latest_run["run_timestamp"],
        "series": {
            cid: {
                "display_name": canonical_stats[cid]["display_name"],
                "target_price": canonical_stats[cid]["target_price"],
                "atl_price": canonical_stats[cid]["atl_price"],
                "avg_7d": canonical_stats[cid]["avg_7d"],
                "avg_30d": canonical_stats[cid]["avg_30d"],
                "dod_change_pct": canonical_stats[cid]["dod_change_pct"],
                "points": history_map.get(cid, []),
            }
            for cid in sorted(all_cids)
            if history_map.get(cid)
        },
    }

    out_dir = Path(docs_data_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "latest.json", "w", encoding="utf-8") as f:
        json.dump(latest_payload, f, ensure_ascii=False, indent=2)
    with open(out_dir / "history.json", "w", encoding="utf-8") as f:
        json.dump(history_payload, f, ensure_ascii=False, indent=2)

    return latest_payload, history_payload, alerts
