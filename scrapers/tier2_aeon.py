from __future__ import annotations

import re
import urllib.parse

import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseScraper, RawListing, ScraperResult


class AeonCityScraper(BaseScraper):
    """Tier 2 supplemental scraper for AEONCITY (Magento). Core AEON prices come from Tier 1 CC CSV."""

    source = "aeoncity"
    display_name = "AEON 網上購物城"
    tier = 2
    base_url = "https://www.aeoncity.com.hk"

    def scrape(self) -> ScraperResult:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-HK,zh-TW;q=0.9,zh;q=0.8,en;q=0.7",
        }
        listings: list[RawListing] = []
        last_status = None

        with httpx.Client(timeout=20.0, follow_redirects=True, headers=headers) as client:
            # Visit homepage first to acquire Magento region/session cookies
            try:
                client.get(f"{self.base_url}/kh_zh/")
            except Exception:
                pass

            search_url = f"{self.base_url}/kh_zh/catalogsearch/result/?q={urllib.parse.quote('紙尿片')}"
            resp = client.get(search_url)
            last_status = resp.status_code
            if resp.status_code != 200:
                return ScraperResult(
                    source=self.source,
                    display_name=self.display_name,
                    tier=self.tier,
                    status="degraded",
                    http_status=last_status,
                    error_message=f"HTTP {last_status} on Magento search (Tier 1 AEON 數據照常提供)",
                )

            soup = BeautifulSoup(resp.text, "lxml")
            cards = soup.select("li.product-item, div.product-item-info")
            seen_urls: set[str] = set()
            for card in cards:
                link = card.select_one("a.product-item-link")
                if not link:
                    continue
                title = link.get_text(" ", strip=True)
                href = str(link.get("href") or "").strip()
                if not title or href in seen_urls:
                    continue

                price_el = card.select_one("span[data-price-amount]")
                price = 0.0
                if price_el and price_el.get("data-price-amount"):
                    try:
                        price = float(price_el["data-price-amount"])
                    except ValueError:
                        price = 0.0
                if price <= 0:
                    ptxt = card.get_text(" ", strip=True)
                    pm = re.search(r"\$\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)", ptxt)
                    if pm:
                        price = float(pm.group(1).replace(",", ""))
                if price <= 0:
                    continue

                seen_urls.add(href)
                listings.append(
                    RawListing(
                        source=self.source,
                        tier=self.tier,
                        merchant_key="aeon",
                        merchant_name="AEON",
                        raw_title=title,
                        raw_brand="",
                        raw_price=price,
                        in_stock=True,
                        url=href or search_url,
                        origin_hint="hk_official",
                    )
                )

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
            http_status=last_status,
            error_message="Magento 頁面未返回可解析商品卡（可能為動態載入，Tier 1 AEON 數據照常提供）",
        )
