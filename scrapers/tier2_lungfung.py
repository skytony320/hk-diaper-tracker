from __future__ import annotations

import html
import random
import time
import urllib.parse
from typing import Any

import httpx

from scrapers.base import BaseScraper, RawListing, ScraperResult


class LungFungMallScraper(BaseScraper):
    """Tier 2: Lung Fung Mall (WooCommerce Store API)."""

    source = "lungfung_mall"
    display_name = "龍豐 Mall"
    tier = 2
    base_url = "https://eshop.lungfung.hk"

    def __init__(self, category_id: int = 71):
        self.category_id = category_id

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/json",
            "Accept-Language": "zh-HK,zh;q=0.9,en;q=0.8",
        }

    def _extract_price(self, prices: dict[str, Any], key: str) -> float:
        raw = prices.get(key)
        if raw in (None, ""):
            return 0.0
        minor = int(prices.get("currency_minor_unit") or 0)
        return float(raw) / (10 ** minor)

    def scrape(self) -> ScraperResult:
        endpoints = [
            f"{self.base_url}/wp-json/wc/store/v1/products?category={self.category_id}&per_page=100",
            f"{self.base_url}/wp-json/wc/store/v1/products?per_page=100&search={urllib.parse.quote('紙尿片')}",
            f"{self.base_url}/wp-json/wc/store/v1/products?per_page=100&search={urllib.parse.quote('尿片')}",
        ]
        seen_ids: set[int] = set()
        listings: list[RawListing] = []
        last_status = None
        errors: list[str] = []

        with httpx.Client(timeout=20.0, follow_redirects=True, headers=self._headers()) as client:
            for url in endpoints:
                try:
                    resp = client.get(url)
                    last_status = resp.status_code
                    if resp.status_code != 200:
                        errors.append(f"HTTP {resp.status_code} on {url}")
                        continue
                    items = resp.json()
                    if not isinstance(items, list):
                        continue
                    for it in items:
                        pid = it.get("id")
                        if pid in seen_ids:
                            continue
                        seen_ids.add(pid)
                        prices = it.get("prices") or {}
                        price = self._extract_price(prices, "price")
                        reg_price = self._extract_price(prices, "regular_price")
                        if price <= 0:
                            continue
                        title = html.unescape(str(it.get("name") or "")).strip()
                        cats = [html.unescape(str(c.get("name") or "")) for c in it.get("categories", [])]
                        promo = f"網店特價（原價${reg_price:.0f}）" if reg_price > price else ""

                        listings.append(
                            RawListing(
                                source=self.source,
                                tier=self.tier,
                                merchant_key="lungfung",
                                merchant_name="龍豐 Mall",
                                raw_title=title,
                                raw_brand="",
                                raw_price=price,
                                raw_regular_price=reg_price if reg_price > 0 else None,
                                raw_promo_text=promo,
                                in_stock=bool(it.get("is_in_stock", True)),
                                url=str(it.get("permalink") or self.base_url),
                                category_hint=" ".join(cats),
                                extra={"wc_product_id": pid},
                            )
                        )
                except Exception as e:
                    errors.append(f"{type(e).__name__}: {e}")
                time.sleep(random.uniform(0.6, 1.2))

        if listings:
            return ScraperResult(
                source=self.source,
                display_name=self.display_name,
                tier=self.tier,
                status="success",
                listings=listings,
                http_status=last_status,
                raw_count=len(listings),
            )
        return ScraperResult(
            source=self.source,
            display_name=self.display_name,
            tier=self.tier,
            status="degraded",
            listings=[],
            http_status=last_status,
            error_message="; ".join(errors) or "WooCommerce API returned 0 products",
        )
