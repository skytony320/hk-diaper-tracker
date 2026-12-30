from __future__ import annotations

import csv
import io
from typing import Any

import httpx

from scrapers.base import BaseScraper, RawListing, ScraperResult

CC_CSV_URL = "https://online-price-watch.consumer.org.hk/opw/opendata/pricewatch_zh-Hant.csv"

MERCHANT_MAP: dict[str, tuple[str, str]] = {
    "PARKNSHOP": ("parknshop", "百佳 PNS"),
    "WELLCOME": ("wellcome", "惠康 Wellcome"),
    "JASONS": ("marketplace", "Market Place"),
    "WATSONS": ("watsons", "屈臣氏 Watsons"),
    "MANNINGS": ("mannings", "萬寧 Mannings"),
    "AEON": ("aeon", "AEON"),
    "LUNGFUNG": ("lungfung", "龍豐"),
    "DCHFOOD": ("dchfood", "大昌食品"),
}


class ConsumerCouncilScraper(BaseScraper):
    """Tier 1: Hong Kong Consumer Council Online Price Watch Open Data CSV."""

    source = "consumer_council"
    display_name = "消委會網上價格一覽通"
    tier = 1

    def __init__(self, csv_url: str = CC_CSV_URL, timeout: float = 30.0):
        self.csv_url = csv_url
        self.timeout = timeout

    def scrape(self) -> ScraperResult:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "text/csv,text/plain,*/*",
        }
        with httpx.Client(timeout=self.timeout, follow_redirects=True, headers=headers) as client:
            resp = client.get(self.csv_url)
            status_code = resp.status_code
            resp.raise_for_status()
            text = resp.content.decode("utf-8-sig", errors="replace")

        reader = csv.DictReader(io.StringIO(text))
        required_cols = {"貨品分類2", "貨品分類3", "貨品編號", "品牌", "貨品名稱", "超市代號", "價格", "優惠"}
        actual_cols = set(reader.fieldnames or [])
        if not required_cols.issubset(actual_cols):
            missing = sorted(required_cols - actual_cols)
            return ScraperResult(
                source=self.source,
                display_name=self.display_name,
                tier=self.tier,
                status="failed",
                http_status=status_code,
                error_message=f"CSV schema changed, missing columns: {missing}",
            )

        listings: list[RawListing] = []
        for row in reader:
            cat2 = (row.get("貨品分類2") or "").strip()
            cat3 = (row.get("貨品分類3") or "").strip()
            if cat2 != "嬰兒用品" or ("尿片" not in cat3 and "尿褲" not in cat3):
                continue

            price_str = (row.get("價格") or "").strip().replace(",", "").replace("$", "")
            try:
                price = float(price_str)
            except ValueError:
                continue
            if price <= 0:
                continue

            code = (row.get("超市代號") or "").strip().upper()
            mkey, mname = MERCHANT_MAP.get(code, (code.lower(), code))
            prod_id = (row.get("貨品編號") or "").strip()
            url = f"https://online-price-watch.consumer.org.hk/opw/product/{prod_id}" if prod_id else self.csv_url

            listings.append(
                RawListing(
                    source=self.source,
                    tier=self.tier,
                    merchant_key=mkey,
                    merchant_name=mname,
                    raw_title=(row.get("貨品名稱") or "").strip(),
                    raw_brand=(row.get("品牌") or "").strip(),
                    raw_price=price,
                    raw_promo_text=(row.get("優惠") or "").strip(),
                    in_stock=True,
                    url=url,
                    category_hint=cat3,
                    origin_hint="hk_official",
                    extra={"opw_product_id": prod_id, "opw_merchant_code": code},
                )
            )

        status = "success" if listings else "degraded"
        err = "" if listings else "CSV loaded but zero baby diaper rows found."
        return ScraperResult(
            source=self.source,
            display_name=self.display_name,
            tier=self.tier,
            status=status,
            listings=listings,
            http_status=status_code,
            error_message=err,
            raw_count=len(listings),
        )
