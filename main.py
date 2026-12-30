from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

import yaml

# Ensure stdout supports UTF-8 Traditional Chinese & emojis on Windows PowerShell
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from core.analytics import build_analytics_and_exports
from core.notifier import send_alerts
from core.pricing import PricingEngine
from core.storage import DiaperStorage
from scrapers.base import BaseScraper, RawListing, ScraperResult
from scrapers.tier1_consumer_council import ConsumerCouncilScraper
from scrapers.tier2_aeon import AeonCityScraper
from scrapers.tier2_lungfung import LungFungMallScraper
from scrapers.tier2_price_hk import PriceHKScraper
from scrapers.tier2_shopify import ShopifyDiaperScraper
from scrapers.tier3_hktvmall import HKTVmallScraper

BASE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = BASE_DIR / "config"
DATA_DIR = BASE_DIR / "data"
DOCS_DATA_DIR = BASE_DIR / "docs" / "data"
DB_PATH = DATA_DIR / "diaper_prices.db"
HKT = timezone(timedelta(hours=8))

# Canonical 10-platform display order for dashboard health status bar
TEN_PLATFORMS = [
    ("parknshop", "百佳 PNS", 1),
    ("wellcome", "惠康 Wellcome", 1),
    ("watsons", "屈臣氏 Watsons", 1),
    ("mannings", "萬寧 Mannings", 1),
    ("aeon", "AEON", 1),
    ("lungfung", "龍豐 Mall", 2),
    ("savingstore", "Saving Store", 2),
    ("eugenebaby", "荷花網店", 2),
    ("price_hk", "Price.com.hk", 2),
    ("hktvmall", "HKTVmall", 3),
]


def build_scrapers(tier: str) -> list[BaseScraper]:
    scrapers: list[BaseScraper] = []
    wl_path = CONFIG_DIR / "watchlist.json"

    if tier in ("1", "all"):
        scrapers.append(ConsumerCouncilScraper())

    if tier in ("2", "all"):
        scrapers.append(
            ShopifyDiaperScraper(
                source="savingstore",
                display_name="Saving Store",
                base_url="https://savingstore.com.hk",
                merchant_key="savingstore",
                merchant_name="Saving Store",
                fallback_handles=["嬰兒紙尿片-學習褲1", "moony"],
            )
        )
        scrapers.append(
            ShopifyDiaperScraper(
                source="eugenebaby",
                display_name="荷花網店 Eugene Baby",
                base_url="https://mall.eugenebaby.com",
                merchant_key="eugenebaby",
                merchant_name="荷花網店 Eugene Baby",
                fallback_handles=["尿片"],
                origin_hint="hk_official",
            )
        )
        scrapers.append(LungFungMallScraper(category_id=71))
        scrapers.append(AeonCityScraper())
        scrapers.append(PriceHKScraper(wl_path))

    if tier in ("3", "all"):
        scrapers.append(HKTVmallScraper(wl_path))

    return scrapers


def build_ten_platform_health(
    results: list[ScraperResult],
    priced_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    res_by_source = {r.source: r for r in results}
    count_by_merchant: dict[str, int] = {}
    for it in priced_items:
        mk = it["merchant_key"]
        count_by_merchant[mk] = count_by_merchant.get(mk, 0) + 1

    cc_res = res_by_source.get("consumer_council")
    health: list[dict[str, Any]] = []

    for mkey, display_name, tier in TEN_PLATFORMS:
        item_count = count_by_merchant.get(mkey, 0)
        status = "success"
        note = ""
        http_status = None
        duration_sec = 0.0

        if mkey in ("parknshop", "wellcome", "watsons", "mannings"):
            if cc_res:
                status = cc_res.status if item_count > 0 else ("degraded" if cc_res.status == "success" else cc_res.status)
                note = "來源：消委會開放數據" if item_count > 0 else (cc_res.error_message or "今日未收錄L碼貼身片")
                http_status = cc_res.http_status
                duration_sec = cc_res.duration_sec
            else:
                status = "degraded"
                note = "未執行 Tier 1 採集"
        elif mkey == "aeon":
            aeon_res = res_by_source.get("aeoncity")
            if item_count > 0:
                status = "success"
                note = "來源：消委會開放數據"
                if aeon_res and aeon_res.status != "success":
                    note += f"（AEONCITY補充：{aeon_res.error_message}）"
            else:
                status = aeon_res.status if aeon_res else "degraded"
                note = aeon_res.error_message if aeon_res else "未執行採集"
            if aeon_res:
                http_status = aeon_res.http_status
                duration_sec = aeon_res.duration_sec
        elif mkey == "lungfung":
            lf_res = res_by_source.get("lungfung_mall")
            if lf_res:
                status = lf_res.status if item_count > 0 else "degraded"
                note = "來源：消委會 + 龍豐 Mall WooCommerce API" if lf_res.status == "success" else lf_res.error_message
                http_status = lf_res.http_status
                duration_sec = lf_res.duration_sec
            elif item_count > 0:
                status = "success"
                note = "來源：消委會開放數據"
            else:
                status = "degraded"
                note = "未執行 Tier 2 龍豐採集"
        else:
            r = res_by_source.get(mkey)
            if r:
                status = r.status
                note = r.error_message or (f"成功擷取 {r.raw_count} 筆原始商品，符合L碼貼身條件 {item_count} 筆")
                http_status = r.http_status
                duration_sec = r.duration_sec
            else:
                status = "degraded"
                note = f"未執行 Tier {tier} 採集"

        health.append(
            {
                "platform_key": mkey,
                "display_name": display_name,
                "tier": tier,
                "status": status,
                "item_count": item_count,
                "http_status": http_status,
                "duration_sec": round(duration_sec, 2),
                "note": note,
            }
        )

    # Append extra merchants found in Tier 1 (e.g. Market Place, DCH Food)
    for extra_key, extra_name in [("marketplace", "Market Place"), ("dchfood", "大昌食品")]:
        cnt = count_by_merchant.get(extra_key, 0)
        if cnt > 0:
            health.append(
                {
                    "platform_key": extra_key,
                    "display_name": extra_name,
                    "tier": 1,
                    "status": "success",
                    "item_count": cnt,
                    "http_status": cc_res.http_status if cc_res else None,
                    "duration_sec": round(cc_res.duration_sec, 2) if cc_res else 0.0,
                    "note": "來源：消委會開放數據（額外收錄）",
                }
            )
    return health


def print_summary(priced_items: list[dict[str, Any]], health: list[dict[str, Any]]) -> None:
    print("\n================ 10 大平台採集健康度 ================")
    for h in health:
        icon = {"success": "🟢", "degraded": "🟡", "failed": "🔴"}.get(h["status"], "⚪")
        print(f"{icon} [T{h['tier']}] {h['display_name']:<16} | {h['status']:<8} | 有效筆數: {h['item_count']:>2} | {h['note']}")

    valid = sorted(
        [i for i in priced_items if not i["needs_review"] and i.get("unit_price_pure") is not None],
        key=lambda x: x["unit_price_pure"],
    )
    review = [i for i in priced_items if i["needs_review"]]

    print(f"\n================ 首 15 名最平 L 碼貼身紙尿片 (共 {len(valid)} 筆有效 / {len(review)} 筆待審核) ================")
    for idx, i in enumerate(valid[:15], start=1):
        print(
            f"{idx:>2}. ${i['unit_price_pure']:.2f}/片 | {i['merchant_name']:<14} | "
            f"{i['brand_display']} {i['series_display']} | 總價${i['effective_total_price']:.2f}/{i['total_pieces']}片 "
            f"| [{i['pack_type']}/{i['origin_type']}] | {i['raw_title']} | 優惠: {i['promo_note'] or '-'}"
        )
    if review:
        print(f"\n--- 待審核項目 ({len(review)}) ---")
        for r in review[:10]:
            print(f"  ⚠️ {r['merchant_name']} | {r['raw_title']} | ${r['raw_price']} | 原因: {r['review_reason']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="香港嬰兒大碼 (L碼) 貼身紙尿片全網格價系統")
    parser.add_argument("--tier", choices=["1", "2", "3", "all"], default="all", help="指定抓取層級")
    parser.add_argument("--dry-run", action="store_true", help="試跑模式（不寫入資料庫與 docs JSON）")
    parser.add_argument("--rebuild-dashboard", action="store_true", help="僅從現有 SQLite 重建前端 JSON")
    parser.add_argument("--export-csv", nargs="?", const="DEFAULT", help="匯出最新結果至 UTF-8 BOM CSV")
    args = parser.parse_args()

    with open(CONFIG_DIR / "settings.yaml", "r", encoding="utf-8") as f:
        settings = yaml.safe_load(f)
    with open(CONFIG_DIR / "shipping_rules.json", "r", encoding="utf-8") as f:
        shipping_rules = json.load(f)

    storage = DiaperStorage(DB_PATH)

    if args.rebuild_dashboard:
        latest, _, alerts = build_analytics_and_exports(storage, settings, shipping_rules, DOCS_DATA_DIR)
        print(f"[Rebuild] 已重建儀表板數據：{latest['kpi']['valid_sku_count']} 筆有效商品，{len(alerts)} 筆警報。")
        return 0

    if args.export_csv:
        out_path = (
            DATA_DIR / f"diaper_export_{datetime.now(HKT).strftime('%Y%m%d_%H%M%S')}.csv"
            if args.export_csv == "DEFAULT"
            else Path(args.export_csv)
        )
        saved = storage.export_latest_csv(out_path)
        print(f"[Export] 已匯出 CSV：{saved}")
        return 0

    t0 = time.perf_counter()
    engine = PricingEngine.from_config_dir(CONFIG_DIR)
    scrapers = build_scrapers(args.tier)

    results: list[ScraperResult] = []
    all_raw: list[RawListing] = []
    for s in scrapers:
        print(f"[Scrape] Tier {s.tier} - {s.display_name} ...")
        res = s.safe_scrape()
        results.append(res)
        all_raw.extend(res.listings)
        print(f"   -> status={res.status}, raw={res.raw_count}, time={res.duration_sec:.1f}s" + (f" | {res.error_message}" if res.error_message else ""))

    # Process & deduplicate identical (merchant_key, raw_title, effective_total_price, promo_text)
    priced_items: list[dict[str, Any]] = []
    seen_sig: set[tuple[str, str, float, str]] = set()
    for raw in all_raw:
        item = engine.process_listing(raw)
        if not item:
            continue
        sig = (item.merchant_key, item.raw_title, item.effective_total_price, item.promo_text)
        if sig in seen_sig:
            continue
        seen_sig.add(sig)
        priced_items.append(item.to_dict())

    health = build_ten_platform_health(results, priced_items)
    total_duration = time.perf_counter() - t0
    print_summary(priced_items, health)

    if args.dry_run:
        print("\n[Dry-Run] 試跑完成，未寫入資料庫或儀表板檔案。")
        return 0

    run_id, ts, run_date = storage.save_run(priced_items, health, total_duration)
    _, _, alerts = build_analytics_and_exports(storage, settings, shipping_rules, DOCS_DATA_DIR)
    notified = send_alerts(alerts, run_date)
    storage.save_alerts(run_id, run_date, alerts, notified=notified)
    print(f"\n[Done] Run #{run_id} ({ts}) 已寫入 {DB_PATH} 及 {DOCS_DATA_DIR}，耗時 {total_duration:.1f}s。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
