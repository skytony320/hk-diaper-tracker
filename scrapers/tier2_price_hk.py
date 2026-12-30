from __future__ import annotations

import json
import random
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Optional

import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseScraper, RawListing, ScraperResult


class PriceHKScraper(BaseScraper):
    """Tier 2 Watchlist-driven Price.com.hk radar (polite 3-6s delay, hk_official vs parallel tagging)."""

    source = "price_hk"
    display_name = "Price.com.hk"
    tier = 2
    base_url = "https://www.price.com.hk"

    def __init__(self, watchlist_path: str | Path):
        self.watchlist_path = Path(watchlist_path)

    def _load_watchlist(self) -> dict[str, Any]:
        with open(self.watchlist_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("price_hk", {})

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-HK,zh-TW;q=0.9,zh;q=0.8,en;q=0.7",
            "Referer": "https://www.price.com.hk/",
        }

    def _detect_origin(self, text: str) -> Optional[str]:
        if "水貨" in text or "平行進口" in text:
            return "parallel"
        if "行貨" in text:
            return "hk_official"
        return None

    def _parse_listing_html(self, html_text: str, page_url: str) -> list[RawListing]:
        soup = BeautifulSoup(html_text, "lxml")
        listings: list[RawListing] = []
        seen_urls: set[str] = set()

        # Price.com.hk product cards in category/search pages
        cards = soup.select("li.item, div.item, div.product-item, div.column-content")
        for card in cards:
            link = card.select_one("a[href*='product.php?p=']")
            if not link:
                continue
            title = link.get_text(" ", strip=True)
            href = str(link.get("href") or "").strip()
            if not title or len(title) < 4:
                continue
            full_url = href if href.startswith("http") else f"{self.base_url}/{href.lstrip('/')}"
            if full_url in seen_urls:
                continue

            card_text = card.get_text(" ", strip=True)
            # Extract lowest price in card (HK$XX or $XX)
            pm = re.findall(r"(?:HK)?\$\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)", card_text)
            if not pm:
                continue
            prices = [float(p.replace(",", "")) for p in pm if 20 <= float(p.replace(",", "")) <= 2000]
            if not prices:
                continue
            price = min(prices)

            origin = self._detect_origin(card_text)
            promo_notes = []
            if origin == "hk_official":
                promo_notes.append("行貨")
            elif origin == "parallel":
                promo_notes.append("水貨/平行進口")
            if "自取" in card_text or "現金" in card_text:
                promo_notes.append("現金自取價參考")

            seen_urls.add(full_url)
            listings.append(
                RawListing(
                    source=self.source,
                    tier=self.tier,
                    merchant_key="price_hk",
                    merchant_name="Price.com.hk",
                    raw_title=title,
                    raw_brand="",
                    raw_price=price,
                    raw_promo_text=" · ".join(promo_notes),
                    in_stock=True,
                    url=full_url,
                    origin_hint=origin,
                )
            )
        return listings

    def scrape(self) -> ScraperResult:
        wl = self._load_watchlist()
        urls_to_fetch: list[str] = []
        if wl.get("category_url"):
            urls_to_fetch.append(wl["category_url"])
        for u in wl.get("product_urls", []):
            urls_to_fetch.append(u)
        for kw in wl.get("keywords", [])[:3]:
            urls_to_fetch.append(f"{self.base_url}/search.php?g=A&q={urllib.parse.quote(kw)}")

        if not urls_to_fetch:
            return ScraperResult(
                source=self.source,
                display_name=self.display_name,
                tier=self.tier,
                status="degraded",
                error_message="watchlist.json 未設定 price_hk 目標網址或關鍵字",
            )

        listings: list[RawListing] = []
        seen_urls: set[str] = set()
        last_status: Optional[int] = None
        errors: list[str] = []

        with httpx.Client(http2=True, timeout=20.0, follow_redirects=True, headers=self._headers()) as client:
            for idx, url in enumerate(urls_to_fetch):
                if idx > 0:
                    time.sleep(random.uniform(3.0, 5.5))
                try:
                    resp = client.get(url)
                    last_status = resp.status_code
                    if resp.status_code in (403, 429):
                        errors.append(f"HTTP {resp.status_code} on {url}")
                        continue
                    if resp.status_code != 200:
                        errors.append(f"HTTP {resp.status_code} on {url}")
                        continue
                    if "captcha" in resp.text.lower() or "cloudflare" in resp.text.lower()[:2000]:
                        errors.append(f"WAF/Challenge detected on {url}")
                        continue
                    parsed = self._parse_listing_html(resp.text, url)
                    for item in parsed:
                        if item.url not in seen_urls:
                            seen_urls.add(item.url)
                            listings.append(item)
                except Exception as e:
                    errors.append(f"{type(e).__name__}: {e}")

        if listings:
            return ScraperResult(
                source=self.source,
                display_name=self.display_name,
                tier=self.tier,
                status="success" if not errors else "degraded",
                listings=listings,
                http_status=last_status,
                error_message="; ".join(errors[:2]),
                raw_count=len(listings),
            )
        return ScraperResult(
            source=self.source,
            display_name=self.display_name,
            tier=self.tier,
            status="degraded",
            listings=[],
            http_status=last_status,
            error_message="; ".join(errors[:3]) or "Price.com.hk 未返回符合條件報價（可能受反爬限制）",
        )
